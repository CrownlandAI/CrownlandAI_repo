# =============================================================================
# NeuroTrust Backend Module
# File: ws_dialog.py
# Version: 2.0
# Date: 2026-02-13
# Change Scope:
# - Replaced legacy admin_task_bundle with internal artifact generator
# - Added structured intake packet generation
# - Added human review gate logic
# - Added review email with session link (no attachments)
# - Integrated taxonomy-driven task processing (Embedding 16)
# =============================================================================
# ws_dialog.py
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import uuid
from typing import Any, Dict, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.api.dialog_common import BotDialogCommon
from backend.api.neurotrust.rag import build_neurotrust_grounding
from backend.api.voice_stream_handler import handle_voice_turn
from backend.core.guards.ethics import embedding_guard
from backend.core.llm.response import generate_response
from backend.core.memory import log_turn
from backend.core.notifications.emailer import send_email
from backend.core.openai_utils import completion_token_parameter, resolve_chat_temperature
from backend.core.session_memory import SessionMemory, build_memory_sections
from scripts import log_session

ws_router_dialog = APIRouter()

BOT_NAME = "neurotrust"
NEUROTRUST_PERSONA = "neurotrust"
IO_MODE = "voice"

log = logging.getLogger("crownland.neurotrust.dialog")
SESSION_MEMORIES: Dict[str, SessionMemory] = {}
COMMONS = BotDialogCommon(BOT_NAME, logger=log)

NEUROTRUST_CLOSING_LINE = (
    "Thank you for sharing. I’ll document this and have our team follow up by email. "
    "We’ll be in touch soon. Take care."
)

# Optional safety net to auto-finalise after many turns; set to None to disable.
AUTO_FINALISE_TURN_LIMIT = 40


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        return float(raw)
    except (TypeError, ValueError):
        return default


END_INTENT_MIN_CONFIDENCE = _env_float("NEUROTRUST_END_INTENT_MIN_CONFIDENCE", 0.75)


async def _maybe_await(value):
    """Support both sync and async logging helpers."""
    if hasattr(value, "__await__"):
        return await value
    return value


def _looks_like_closing_line(text: str) -> bool:
    """
    Detect the closing statement even with small wording/grammar drift.
    This keeps session finalisation robust when the model paraphrases.
    """
    if not text:
        return False
    normalized = " ".join(str(text).lower().split())
    canonical = " ".join(NEUROTRUST_CLOSING_LINE.lower().split())
    if canonical in normalized:
        return True

    has_document = ("document" in normalized) or ("summar" in normalized)
    has_follow_up = bool(re.search(r"\bfollow(?:s|ed|ing)?\s+up\b", normalized)) or ("follow-up" in normalized)
    has_email = "email" in normalized
    has_touch = ("be in touch" in normalized) or ("in touch soon" in normalized)
    has_take_care = "take care" in normalized

    # Require follow-up+email and at least one ending marker.
    return bool(has_document and has_follow_up and has_email and (has_touch or has_take_care))


def _is_explicit_wrapup_request(text: str) -> bool:
    """
    Deterministic close intent from explicit wrap-up wording.
    Intentionally excludes soft/ambiguous phrases like "no thanks".
    """
    if not text:
        return False
    normalized = " ".join(str(text).lower().split())
    markers = (
        "wrap up",
        "proceed to summar",
        "proceed to wrap",
        "please summarize",
        "summarize and close",
        "move to summary",
        "close this session",
        "end this session",
        "bitte abschließ",
        "bitte abschliess",
        "zusammenfassen und beenden",
    )
    return any(marker in normalized for marker in markers)


def _extract_json_block(text: str) -> Dict[str, Any]:
    """Best-effort JSON extraction from a string or fenced block."""
    if not text:
        return {}
    try:
        candidate = json.loads(text)
        if isinstance(candidate, dict):
            return candidate
    except Exception:
        pass

    m = re.search(r"```json\s*([\s\S]*?)\s*```", text, re.IGNORECASE)
    if m:
        try:
            block = json.loads(m.group(1))
            if isinstance(block, dict):
                return block
        except Exception:
            pass

    try:
        block = json.loads(text.strip())
        if isinstance(block, dict):
            return block
    except Exception:
        pass

    return {}


async def _llm_end_session_intent(
    *,
    user_text: str,
    assistant_text: str = "",
) -> tuple[bool, float, str, str]:
    """
    Language-agnostic end-of-session classifier.
    Returns: (end_session, confidence, reason, model_name).
    """
    text = (user_text or "").strip()
    if not text:
        return False, 0.0, "empty_input", ""
    if not os.getenv("OPENAI_API_KEY"):
        return False, 0.0, "missing_openai_key", ""

    model_name = (os.getenv("OPENAI_CLASSIFIER_MODEL") or "gpt-4o-mini").strip() or "gpt-4o-mini"
    system_prompt = (
        "You are a strict intent classifier for session termination. "
        "Decide whether the user explicitly wants to end or wrap up the current session now. "
        "Work language-agnostically across all languages. "
        "Return STRICT JSON only with keys: "
        "end_session (boolean), confidence (0..1), reason (short string). "
        "Set end_session=true only for explicit closure intent (e.g., done, that's all, wrap up, no more, stop now). "
        "If ambiguous or user still provides new information, set end_session=false."
    )
    user_prompt = (
        f"Latest user message:\n{text}\n\n"
        f"Latest assistant message:\n{(assistant_text or '').strip()}\n\n"
        "JSON:"
    )

    def _call_classifier() -> tuple[bool, float, str, str]:
        try:
            from openai import OpenAI
        except Exception:
            return False, 0.0, "openai_import_failed", model_name

        client = OpenAI()
        send_temp, _ = resolve_chat_temperature(model_name, 0.0)
        token_param = completion_token_parameter(model_name)
        req: Dict[str, Any] = {
            "model": model_name,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        req[token_param] = 120
        if send_temp is not None:
            req["temperature"] = send_temp

        resp = client.chat.completions.create(**req)
        content = ""
        try:
            message = resp.choices[0].message
            content = (getattr(message, "content", None) or "").strip()
        except Exception:
            content = ""

        parsed = _extract_json_block(content) if content else {}
        if not parsed:
            return False, 0.0, "unparsable_classifier_output", model_name

        end_session = bool(parsed.get("end_session") is True)
        try:
            confidence = float(parsed.get("confidence", 0.0))
        except Exception:
            confidence = 0.0
        confidence = max(0.0, min(1.0, confidence))
        reason = str(parsed.get("reason") or "").strip()[:120]
        return end_session, confidence, (reason or "ok"), model_name

    try:
        return await asyncio.to_thread(_call_classifier)
    except Exception:
        return False, 0.0, "classifier_exception", model_name


async def _evaluate_turn_completion_state(
    *,
    turn_index: int,
    user_text: str,
    assistant_text: str,
) -> Dict[str, Any]:
    """
    Build a deterministic, per-turn completion decision contract.
    This object is emitted every turn (log + backend event) and is the single
    source of truth for whether the session should finalize.
    """
    explicit_wrapup = _is_explicit_wrapup_request(user_text)
    bot_closing_line = _looks_like_closing_line(assistant_text)
    turn_limit_reached = bool(AUTO_FINALISE_TURN_LIMIT and turn_index >= AUTO_FINALISE_TURN_LIMIT)

    semantic_eval: Dict[str, Any] = {
        "evaluated": False,
        "end_session": False,
        "accepted": False,
        "confidence": 0.0,
        "reason": "",
        "model": "",
        "threshold": END_INTENT_MIN_CONFIDENCE,
    }

    user_len = len((user_text or "").strip())
    can_eval_semantic = (not explicit_wrapup) and turn_index >= 2 and 1 <= user_len <= 420

    if can_eval_semantic:
        end_session, confidence, reason, model = await _llm_end_session_intent(
            user_text=user_text,
            assistant_text=assistant_text,
        )
        semantic_eval.update(
            {
                "evaluated": True,
                "end_session": bool(end_session),
                "confidence": float(confidence),
                "reason": reason,
                "model": model,
                "accepted": bool(end_session and confidence >= END_INTENT_MIN_CONFIDENCE),
            }
        )

    reasons: list[str] = []
    if bot_closing_line:
        reasons.append("bot_closing_line")
    if explicit_wrapup:
        reasons.append("user_wrapup_request")
    if semantic_eval.get("accepted"):
        reasons.append("semantic_wrapup_any_language")
    if turn_limit_reached:
        reasons.append("turn_limit")

    end_session_now = bool(reasons)
    if bot_closing_line or explicit_wrapup or turn_limit_reached:
        confidence = 1.0
    elif semantic_eval.get("accepted"):
        confidence = float(semantic_eval.get("confidence") or 0.0)
    else:
        confidence = 0.0

    return {
        "turn_index": turn_index,
        "end_session": end_session_now,
        "confidence": confidence,
        "reasons": reasons,
        "signals": {
            "bot_closing_line": bot_closing_line,
            "explicit_wrapup": explicit_wrapup,
            "turn_limit_reached": turn_limit_reached,
            "semantic": semantic_eval,
        },
    }


async def _emit_turn_completion_state(
    *,
    sid: str,
    state: Dict[str, Any],
    user_id: str | None,
) -> None:
    """Publish completion decision to backend logs only (never to frontend)."""
    payload = {"type": "turn_completion_state", **state}
    try:
        await _maybe_await(
            log_session.log_event(
                BOT_NAME,
                sid,
                payload,
                persona=NEUROTRUST_PERSONA,
                io_mode=IO_MODE,
                user_id=user_id,
                source="ws",
            )
        )
    except Exception:
        pass


def _build_review_link(sid: str) -> str:
    """
    Return a review URL if configured, otherwise just return the session id.
    Env options:
      - NEUROTRUST_REVIEW_URL_TEMPLATE="https://.../neurotrust/review/{sid}"
      - NEUROTRUST_REVIEW_BASE_URL="https://.../neurotrust/review"
    """
    tpl = (os.getenv("NEUROTRUST_REVIEW_URL_TEMPLATE") or "").strip()
    if tpl and "{sid}" in tpl:
        return tpl.replace("{sid}", sid)

    base = (os.getenv("NEUROTRUST_REVIEW_BASE_URL") or "").strip().rstrip("/")
    if base:
        return f"{base}/{sid}"

    return sid


async def _generate_internal_artifacts(
    sid: str,
    memory: SessionMemory,
    *,
    persona: str,
    io_mode: str,
    user_id: str | None,
) -> Dict[str, Any]:
    """
    Option B:
    Generate internal artifacts AFTER session completion via a separate LLM call.
    Output contract:
      - human_review_brief (string)
      - structured_intake_packet (object)
      - review_status (must be pending_human_review)
      - version fields if available
    No heuristic fallbacks; on failure return empty artifacts with error flags.
    """
    summary = ""
    recent = ""
    full_dialogue = ""
    context_sections: list[str] = []

    try:
        summary = memory.summary_text()
    except Exception:
        log.exception("Internal artifacts: failed to read memory summary (sid=%s)", sid)

    try:
        recent = memory.format_recent_dialogue(persona, limit=6)
    except Exception:
        log.exception("Internal artifacts: failed to read recent dialogue (sid=%s)", sid)

    try:
        full_dialogue = memory.full_dialogue(persona)
    except Exception:
        log.exception("Internal artifacts: failed to read full dialogue (sid=%s)", sid)

    try:
        context_sections = build_memory_sections(memory, persona, recent_limit=6)
    except Exception:
        log.exception("Internal artifacts: failed to build memory sections (sid=%s)", sid)

    # Keep prompt bounded
    transcript = (full_dialogue or "").strip()
    if len(transcript) > 14000:
        transcript = transcript[-14000:]

    admin_prompt = (
        "You are NeuroTrust internal post-session artifact generator.\n"
        "Generate TWO internal artifacts for PSD-USA human review and downstream intake.\n"
        "Strict rules:\n"
        "- Do NOT diagnose or provide therapy.\n"
        "- Do NOT promise certification.\n"
        "- Human review is mandatory before any downstream document generation.\n"
        "- Use the PSD Task Taxonomy (Category_Code) and the Task_State model.\n"
        "- If user lacks functional limitation and seeks only convenience, set integrity_flags accordingly and keep tasks empty.\n"
        "\n"
        "Return STRICT JSON only with these top-level keys:\n"
        "{\n"
        '  "human_review_brief": string,\n'
        '  "structured_intake_packet": object,\n'
        '  "review_status": "pending_human_review",\n'
        '  "integrity_flags": array of strings,\n'
        '  "errors": array of strings\n'
        "}\n"
        "\n"
        "structured_intake_packet schema (strict):\n"
        "{\n"
        '  "session_id": string,\n'
        '  "client_first_name": string or "",\n'
        '  "dog_name": string or "",\n'
        '  "functional_limitation_summary": string,\n'
        '  "tasks": [\n'
        "    {\n"
        '      "task_id": string,\n'
        '      "category_code": string,  # one of INT, ALT, DPS, COG, SOC, NGT, SAF, MED-X, MOB-X, PRES\n'
        '      "trigger_description": string,\n'
        '      "dog_behavior_spec": string,\n'
        '      "functional_outcome": string,\n'
        '      "task_state": string,  # Observed | Emerging | Developmental\n'
        '      "confidence_level": string,  # High | Medium | Low\n'
        '      "cross_domain_flag": string,  # MED-X | MOB-X | -\n'
        '      "evidence_state": string,  # Pre-Video | In-Training | Video-Ready | Verified\n'
        '      "video_target": string,\n'
        '      "integrity_flags": [string]\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "\n"
        "human_review_brief requirements:\n"
        "- Short, readable narrative.\n"
        "- Summarize functional limitation(s).\n"
        "- For each task: Trigger → Behavior → Outcome + Task_State + Confidence.\n"
        "- Explicitly include: Review_Status = Pending Human Review.\n"
        "- Include any integrity flags and any clarification gaps.\n"
        "\n"
        "Inputs:\n"
        f"Session ID: {sid}\n"
        f"Persona: {persona}\n"
        f"IO mode: {io_mode}\n"
        f"User ID: {user_id or '-'}\n"
        "\n"
        f"System summary:\n{summary}\n\n"
        f"Recent dialogue:\n{recent}\n\n"
        f"Full dialogue transcript:\n{transcript}\n"
    )

    parsed: Dict[str, Any] = {}
    timeout_s = 18
    try:
        raw_timeout = os.getenv("NEUROTRUST_INTERNAL_ARTIFACTS_TIMEOUT_S")
        if raw_timeout:
            timeout_s = max(5, int(raw_timeout))
    except Exception:
        timeout_s = 18

    try:
        def _compute() -> str:
            # RAG context is already embedded into memory sections (and RAG was used during the session),
            # but we pass memory-derived sections as grounding to bias the post-pass toward your embeddings.
            return generate_response(
                admin_prompt,
                persona,
                grounding=context_sections,
                mode="text",
                session_id=None,
                bot=BOT_NAME,
                temperature=0.1,
            )

        raw = await asyncio.wait_for(asyncio.to_thread(_compute), timeout=timeout_s)
        parsed = _extract_json_block(raw) if isinstance(raw, str) else {}
    except asyncio.TimeoutError:
        parsed = {"errors": [f"timeout_{timeout_s}s"]}
        log.warning("Internal artifacts generation timed out (sid=%s)", sid)
    except Exception as exc:
        parsed = {"errors": [f"llm_exception:{exc.__class__.__name__}"]}
        log.exception("Internal artifacts generation failed (sid=%s)", sid)

    if not isinstance(parsed, dict):
        parsed = {"errors": ["invalid_payload_type"]}

    # Normalize minimal required keys
    human_review_brief = str(parsed.get("human_review_brief") or "").strip()
    structured_packet = parsed.get("structured_intake_packet")
    if not isinstance(structured_packet, dict):
        structured_packet = {}

    review_status = str(parsed.get("review_status") or "").strip() or "pending_human_review"
    integrity_flags = parsed.get("integrity_flags")
    if not isinstance(integrity_flags, list):
        integrity_flags = []
    errors = parsed.get("errors")
    if not isinstance(errors, list):
        errors = []

    out = {
        "human_review_brief": human_review_brief,
        "structured_intake_packet": structured_packet,
        "review_status": review_status,
        "integrity_flags": integrity_flags,
        "errors": errors,
    }

    try:
        await _maybe_await(
            log_session.log_event(
                BOT_NAME,
                sid,
                {
                    "type": "internal_artifacts",
                    "persona": persona,
                    "io_mode": io_mode,
                    "review_status": review_status,
                    "integrity_flags": integrity_flags,
                    "errors": errors,
                    "data": out,
                },
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
                source="ws",
            )
        )
    except Exception:
        pass

    return out


async def _send_review_email(
    *,
    sid: str,
    persona: str,
    io_mode: str,
    user_id: str | None,
    review_link: str,
) -> None:
    """
    Send a minimal review email (no attachments, no transcript, no inferred tasks).
    """
    to_addr = os.getenv("NEUROTRUST_TASK_EMAIL_TO") or os.getenv("PSD_TASK_EMAIL_TO")
    if not to_addr:
        log.warning("NeuroTrust review email skipped (no recipient configured)", extra={"sid": sid})
        try:
            await _maybe_await(
                log_session.log_event(
                    BOT_NAME,
                    sid,
                    {"type": "task_email", "sent": False, "reason": "missing_to_addr"},
                    persona=persona,
                    io_mode=io_mode,
                    user_id=user_id,
                    source="ws",
                )
            )
        except Exception:
            pass
        return

    subject = f"NeuroTrust Review Required – Session {sid}"
    body_lines = [
        f"Session: {sid}",
        f"Review: {review_link}",
        f"Persona: {persona}",
        f"IO mode: {io_mode}",
        f"User ID: {user_id or '-'}",
        "",
        "Internal artifacts have been generated and are pending human review.",
        "No documents are attached. Use the review link/session ID to open the case.",
    ]

    send_ok = False
    reason: Optional[str] = None
    try:
        send_ok = bool(
            send_email(
                subject=subject,
                body="\n".join(body_lines),
                to_addrs=[to_addr],
                from_addr=os.getenv("NEUROTRUST_TASK_EMAIL_FROM") or os.getenv("SMTP_FROM"),
                smtp_host=os.getenv("SMTP_HOST"),
                smtp_port=int(os.getenv("SMTP_PORT", "587") or 587),
                smtp_user=os.getenv("SMTP_USER"),
                smtp_password=os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS"),
                use_starttls=True,
            )
        )
        if not send_ok:
            reason = "send_email_false"
    except Exception as exc:
        reason = f"exception:{exc.__class__.__name__}"
        log.exception("Failed to send NeuroTrust review email for sid=%s", sid)

    try:
        payload: Dict[str, Any] = {"type": "task_email", "sent": bool(send_ok), "to": to_addr, "review_link": review_link}
        if not send_ok and reason:
            payload["reason"] = reason
        await _maybe_await(
            log_session.log_event(
                BOT_NAME,
                sid,
                payload,
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
                source="ws",
            )
        )
    except Exception:
        pass


async def _finalise_session(
    ws: WebSocket,
    *,
    sid: str,
    memory: SessionMemory,
    user_id: str | None,
    persona: str,
    io_mode: str,
    send_closing_line: bool = True,
) -> None:
    """Send closing line, generate internal artifacts, send review email, and close the socket."""
    if getattr(ws.state, "completed", False):
        return
    ws.state.completed = True

    memory_sections = build_memory_sections(memory, persona, recent_limit=3)
    use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
    enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}

    try:
        if send_closing_line:
            await handle_voice_turn(
                ws,
                bot_name=BOT_NAME,
                persona=persona,
                filtered_text="__session_finalise__",
                grounding=None,
                memory_sections=memory_sections,
                io_mode=io_mode,
                sid=sid,
                user_id=user_id,
                source="ws",
                log_session=log_session,
                log_turn=log_turn,
                generate_response_fn=generate_response,
                use_streaming=use_streaming,
                enable_realtime=enable_realtime,
                temperature=0.2,
                turn_index=None,
                research_mode="inline",
                research_decision=None,
                should_interrupt=lambda: False,
                prefill_messages=None,
                precomputed_text=NEUROTRUST_CLOSING_LINE,
            )
    except Exception:
        log.exception("Failed to send final closing line for NeuroTrust (sid=%s)", sid)

    try:
        # Option B: generate internal artifacts after session completion
        await _generate_internal_artifacts(
            sid,
            memory,
            persona=persona,
            io_mode=io_mode,
            user_id=user_id,
        )
        await _maybe_await(
            log_session.log_event(
                BOT_NAME,
                sid,
                {"type": "session_completed"},
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
                source="ws",
            )
        )
    except Exception:
        log.exception("Failed to persist internal artifacts for NeuroTrust (sid=%s)", sid)

    try:
        review_link = _build_review_link(sid)
        await _send_review_email(
            sid=sid,
            persona=persona,
            io_mode=io_mode,
            user_id=user_id,
            review_link=review_link,
        )
    except Exception:
        log.exception("Failed to send review email for NeuroTrust (sid=%s)", sid)

    try:
        await ws.send_json({"type": "session_completed", "sid": sid})
        await ws.close()
    except Exception:
        pass


@ws_router_dialog.websocket("/ws/dialog")
async def neurotrust_dialog(ws: WebSocket):
    await ws.accept()
    sid = str(uuid.uuid4())
    ws.state.sid = sid
    ws.state.turn_index = 0
    ws.state.interrupt_requested = False
    memory = SessionMemory()
    SESSION_MEMORIES[sid] = memory

    user_id = ws.headers.get("X-User-ID") or ws.query_params.get("user")
    await ws.send_json({"type": "ready", "sid": sid})

    async def _finalise_after_disconnect(reason: str) -> None:
        """Best-effort finalisation when the socket disappears before explicit completion."""
        if getattr(ws.state, "completed", False):
            return
        try:
            await _maybe_await(
                log_session.log_event(
                    BOT_NAME,
                    sid,
                    {"type": "disconnect_finalise", "reason": reason},
                    persona=NEUROTRUST_PERSONA,
                    io_mode=IO_MODE,
                    user_id=user_id,
                    source="ws",
                )
            )
        except Exception:
            pass
        try:
            await _finalise_session(
                ws,
                sid=sid,
                memory=memory,
                user_id=user_id,
                persona=NEUROTRUST_PERSONA,
                io_mode=IO_MODE,
                send_closing_line=False,
            )
        except Exception:
            log.exception("Failed disconnect finalisation for NeuroTrust (sid=%s)", sid)

    try:
        while True:
            try:
                message = await ws.receive()
            except WebSocketDisconnect:
                log.warning("NeuroTrust WS disconnected (sid=%s)", getattr(ws.state, "sid", "n/a"))
                await _finalise_after_disconnect("websocket_disconnect")
                break
            except Exception as exc:
                log.exception("NeuroTrust WS receive failed (sid=%s)", getattr(ws.state, "sid", "n/a"))
                try:
                    await ws.send_json({"type": "diagnostic", "stage": "ws", "level": "error", "detail": str(exc)})
                finally:
                    await _finalise_after_disconnect("receive_exception")
                    break

            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                await _finalise_after_disconnect("disconnect_message")
                break
            if msg_type != "websocket.receive":
                continue

            raw_text = message.get("text") or ""
            payload = None
            payload_type = None
            if raw_text:
                try:
                    candidate = json.loads(raw_text)
                except Exception:
                    candidate = None
                if isinstance(candidate, dict):
                    payload = candidate
                    payload_type = str(candidate.get("type") or "").strip().lower()

            if payload_type == "interrupt":
                ws.state.interrupt_requested = True
                reason = str(payload.get("reason") or "client").strip() or "client"
                await ws.send_json({"type": "interrupt", "reason": reason})
                try:
                    await _maybe_await(
                        log_session.log_event(
                            BOT_NAME,
                            sid,
                            {"type": "interrupt", "origin": reason, "source": "client"},
                            persona=NEUROTRUST_PERSONA,
                            io_mode=IO_MODE,
                        )
                    )
                except Exception:
                    pass
                continue

            if payload_type in {"complete", "finalise", "finalize", "end"}:
                complete_reason = str(payload.get("reason") or payload_type).strip() or payload_type
                try:
                    await _maybe_await(
                        log_session.log_event(
                            BOT_NAME,
                            sid,
                            {"type": "session_complete_requested", "reason": complete_reason, "source": "client"},
                            persona=NEUROTRUST_PERSONA,
                            io_mode=IO_MODE,
                            user_id=user_id,
                            source="ws",
                        )
                    )
                except Exception:
                    pass
                await _finalise_session(
                    ws,
                    sid=sid,
                    memory=memory,
                    user_id=user_id,
                    persona=NEUROTRUST_PERSONA,
                    io_mode=IO_MODE,
                )
                break

            user_input = raw_text if isinstance(raw_text, str) else ""
            if not user_input.strip():
                await ws.send_json({"type": "diagnostic", "stage": "input", "level": "warn", "detail": "empty"})
                continue

            ws.state.turn_index = getattr(ws.state, "turn_index", 0) + 1
            turn_index = ws.state.turn_index

            guard_result = embedding_guard(user_input, bot=BOT_NAME)
            filtered_text = guard_result.text
            if guard_result.is_empty:
                filtered_text = (user_input or "").strip()

            try:
                log_session.start(sid, NEUROTRUST_PERSONA, IO_MODE, user_id=user_id, source="ws", bot=BOT_NAME)
            except Exception:
                pass

            await COMMONS.log_user_prompt(
                sid,
                filtered_text,
                persona=NEUROTRUST_PERSONA,
                io_mode=IO_MODE,
                user_id=user_id,
                source="ws",
            )

            try:
                await COMMONS.log_guard_event(
                    sid,
                    guard_result,
                    persona=NEUROTRUST_PERSONA,
                    io_mode=IO_MODE,
                    user_id=user_id,
                    source="ws",
                )
            except Exception:
                pass

            handled, _intent = await COMMONS.handle_probe(
                ws,
                sid=sid,
                guard_result=guard_result,
                filtered_text=filtered_text,
                persona=NEUROTRUST_PERSONA,
                io_mode=IO_MODE,
                user_id=user_id,
                source="ws",
                allow_sun_article=False,
            )
            if handled:
                continue

            await ws.send_json({"type": "interrupt"})

            use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
            enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}

            memory_sections = build_memory_sections(memory, NEUROTRUST_PERSONA, recent_limit=2)
            if turn_index and turn_index > 1:
                memory_sections = list(memory_sections or [])
                memory_sections.append(
                    "Session continuity: You already greeted the user at session start. "
                    "Do not repeat greetings or re-openings; continue the ongoing assessment flow with concise follow-ups only."
                )

            ws.state.interrupt_requested = False

            rag_context, rag_meta = build_neurotrust_grounding(
                filtered_text,
                turn_index=turn_index,
                bot=BOT_NAME,
                persona=NEUROTRUST_PERSONA,
            )
            try:
                await _maybe_await(
                    log_session.log_event(
                        BOT_NAME,
                        sid,
                        {
                            "type": "rag_decision",
                            "persona": NEUROTRUST_PERSONA,
                            "use_rag": bool(rag_meta.get("use_rag")),
                            "categories": rag_meta.get("categories") or [],
                            "chunks": rag_meta.get("chunks", 0),
                            "context_chars": rag_meta.get("chars", 0),
                            "turn_index": turn_index,
                        },
                        persona=NEUROTRUST_PERSONA,
                        io_mode=IO_MODE,
                        user_id=user_id,
                        source="ws",
                    )
                )
            except Exception:
                pass

            bot_text = await handle_voice_turn(
                ws,
                bot_name=BOT_NAME,
                persona=NEUROTRUST_PERSONA,
                filtered_text=filtered_text,
                grounding=rag_context,
                memory_sections=memory_sections,
                io_mode=IO_MODE,
                sid=sid,
                user_id=user_id,
                source="ws",
                log_session=log_session,
                log_turn=log_turn,
                generate_response_fn=generate_response,
                use_streaming=use_streaming,
                enable_realtime=enable_realtime,
                temperature=0.3,
                turn_index=turn_index,
                research_mode="inline",
                research_decision=None,
                should_interrupt=lambda: getattr(ws.state, "interrupt_requested", False),
                prefill_messages=None,
                auto_retrieve=False,
            )

            if bot_text:
                memory.add_turn(filtered_text, bot_text)
                completion_state = await _evaluate_turn_completion_state(
                    turn_index=turn_index,
                    user_text=filtered_text,
                    assistant_text=bot_text,
                )
                await _emit_turn_completion_state(sid=sid, state=completion_state, user_id=user_id)

                if completion_state.get("end_session"):
                    try:
                        await _maybe_await(
                            log_session.log_event(
                                BOT_NAME,
                                sid,
                                {"type": "completion_trigger", "reasons": completion_state.get("reasons") or [], "turn_index": turn_index},
                                persona=NEUROTRUST_PERSONA,
                                io_mode=IO_MODE,
                                user_id=user_id,
                                source="ws",
                            )
                        )
                    except Exception:
                        pass

                    signals = completion_state.get("signals") if isinstance(completion_state, dict) else {}
                    bot_closing_line = bool((signals or {}).get("bot_closing_line")) if isinstance(signals, dict) else False
                    await _finalise_session(
                        ws,
                        sid=sid,
                        memory=memory,
                        user_id=user_id,
                        persona=NEUROTRUST_PERSONA,
                        io_mode=IO_MODE,
                        send_closing_line=not bot_closing_line,
                    )
                    break
    finally:
        SESSION_MEMORIES.pop(sid, None)
