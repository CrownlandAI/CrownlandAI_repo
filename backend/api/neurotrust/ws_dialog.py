from __future__ import annotations

import asyncio
import logging
import uuid
import os
import json
import re
from typing import Any, Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.guards.ethics import embedding_guard
from backend.core.llm.response import generate_response
from backend.core.memory import log_turn
from backend.api.voice_stream_handler import handle_voice_turn
from backend.core.session_memory import SessionMemory, build_memory_sections
from backend.api.neurotrust.rag import build_neurotrust_grounding
from backend.core.notifications.emailer import send_email
from backend.core.openai_utils import completion_token_parameter, resolve_chat_temperature
from scripts import log_session
from backend.api.dialog_common import BotDialogCommon

ws_router_dialog = APIRouter()
BOT_NAME = "neurotrust"
NEUROTRUST_PERSONA = "neurotrust"
IO_MODE = "voice"
log = logging.getLogger("crownland.neurotrust.dialog")
SESSION_MEMORIES: Dict[str, SessionMemory] = {}
COMMONS = BotDialogCommon(BOT_NAME, logger=log)
NEUROTRUST_CLOSING_LINE = "Thank you for sharing. I’ll document this and have our team follow up by email. We’ll be in touch soon. Take care."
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
    This keeps session finalisation + task email robust when the model paraphrases.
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
        req = {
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
    This object is emitted every turn (log + websocket) and is the single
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
    can_eval_semantic = (
        (not explicit_wrapup)
        and turn_index >= 2
        and 1 <= user_len <= 420
    )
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


def _extract_json_block(text: str) -> Dict:
    """Best-effort JSON extraction from a string or fenced block."""
    import re
    try:
        candidate = json.loads(text)
        if isinstance(candidate, dict):
            return candidate
    except Exception:
        pass
    if not text:
        return {}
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


async def _log_task_bundle(
    sid: str,
    memory: SessionMemory,
    *,
    persona: str,
    io_mode: str,
    user_id: str | None,
) -> None:
    """
    Fire-and-forget admin logging: summarise conversation + PSD task list.
    Uses LLM with strict JSON ask; logs only (never sent to the user).
    """
    summary = ""
    recent = ""
    full_dialogue = ""
    context_sections: list[str] = []
    llm_fallback_reason: str | None = None

    try:
        summary = memory.summary_text()
    except Exception:
        log.exception("NeuroTrust task bundle: failed to read memory summary (sid=%s)", sid)
    try:
        recent = memory.format_recent_dialogue(persona, limit=3)
    except Exception:
        log.exception("NeuroTrust task bundle: failed to read recent dialogue (sid=%s)", sid)
    try:
        full_dialogue = memory.full_dialogue(persona)
    except Exception:
        log.exception("NeuroTrust task bundle: failed to read full dialogue (sid=%s)", sid)
    try:
        context_sections = build_memory_sections(memory, persona, recent_limit=3)
    except Exception:
        log.exception("NeuroTrust task bundle: failed to build memory sections (sid=%s)", sid)

    full_dialogue_for_prompt = full_dialogue
    if len(full_dialogue_for_prompt) > 12000:
        full_dialogue_for_prompt = full_dialogue_for_prompt[-12000:]

    def _fallback_tasks() -> list[dict]:
        text = " ".join([full_dialogue or "", summary or "", recent or ""]).lower()
        tasks: list[dict] = []
        if any(marker in text for marker in ("panic", "panik", "anxiety", "ansiedad")):
            tasks.append(
                {
                    "trigger": "acute panic or anxiety episode",
                    "impairment": "loses regulation, focus, or communication during escalations",
                    "task": "PSD applies grounding and deep pressure and interrupts escalation early",
                    "priority": "high",
                }
            )
        if any(marker in text for marker in ("airport", "airports", "travel", "flight", "boarding", "security", "tsa")):
            tasks.append(
                {
                    "trigger": "airport or travel stressor environment",
                    "impairment": "reduced ability to navigate queues and transitions safely",
                    "task": "PSD creates space, guides to quieter areas, and supports regulated transitions",
                    "priority": "high",
                }
            )
        if "elevator" in text or "crowd" in text:
            tasks.append(
                {
                    "trigger": "crowded elevator or confined crowded space",
                    "impairment": "loses clear thinking and communication under crowd-induced anxiety",
                    "task": "PSD provides grounding/deep pressure, blocks space, guides to exit",
                    "priority": "high",
                }
            )
        if "work" in text and "communicat" in text:
            tasks.append(
                {
                    "trigger": "workplace anxiety impacting communication",
                    "impairment": "struggles to speak or communicate when anxious",
                    "task": "PSD nudges or interrupts to cue grounding and steady breathing",
                    "priority": "medium",
                }
            )
        if any(marker in text for marker in ("dissociat", "dissozi", "disoci")):
            tasks.append(
                {
                    "trigger": "dissociative episodes or disorientation moments",
                    "impairment": "temporary loss of orientation and goal-directed behavior",
                    "task": "PSD performs tactile interruption and orientation cueing to restore function",
                    "priority": "high",
                }
            )
        if any(marker in text for marker in ("nightmare", "night terror", "albtraum")):
            tasks.append(
                {
                    "trigger": "nightmares or nocturnal panic awakenings",
                    "impairment": "sleep disruption and impaired next-day functioning",
                    "task": "PSD wakes and grounds after nightmares to shorten recovery time",
                    "priority": "medium",
                }
            )
        if not tasks and text.strip():
            tasks.append(
                {
                    "trigger": "psychiatric symptom escalation in daily contexts",
                    "impairment": "functional interruption during stress episodes",
                    "task": "PSD provides grounding interruption and behavioral redirection",
                    "priority": "medium",
                }
            )
        return tasks

    prompt_parts = [
        "Admin-only summarization for NeuroTrust.",
        "Return STRICT JSON with keys: summary (string), task_list (array of {trigger, impairment, task, priority?}), contact_hint (string or null).",
        "Do not address the user. Keep it concise, legal/functional (no diagnoses).",
        "If information is missing, use empty strings and an empty array.",
    ]
    if summary:
        prompt_parts.append(f"Conversation summary (system): {summary}")
    if recent:
        prompt_parts.append(f"Recent dialogue:\n{recent}")
    if full_dialogue_for_prompt:
        prompt_parts.append(f"Full dialogue transcript:\n{full_dialogue_for_prompt}")
    admin_prompt = "\n\n".join(prompt_parts)

    parsed: Dict[str, Any] = {}
    bundle_timeout_s = 14
    try:
        raw_timeout = os.getenv("NEUROTRUST_TASK_BUNDLE_TIMEOUT_S")
        if raw_timeout:
            bundle_timeout_s = max(3, int(raw_timeout))
    except Exception:
        bundle_timeout_s = 14

    try:
        def _compute():
            return generate_response(
                admin_prompt,
                persona,
                grounding=context_sections,
                mode="text",
                session_id=None,
                bot=BOT_NAME,
                temperature=0.2,
            )

        raw = await asyncio.wait_for(asyncio.to_thread(_compute), timeout=bundle_timeout_s)
        parsed = _extract_json_block(raw) if isinstance(raw, str) else {}
        if not parsed:
            llm_fallback_reason = "unparsable_or_non_json"
    except asyncio.TimeoutError:
        llm_fallback_reason = f"timeout_{bundle_timeout_s}s"
        log.warning("NeuroTrust task bundle generation timed out (sid=%s)", sid)
    except Exception as exc:
        llm_fallback_reason = f"llm_exception:{exc.__class__.__name__}"
        log.exception("NeuroTrust task bundle generation failed (sid=%s)", sid)

    fallback_tasks = _fallback_tasks()
    if not isinstance(parsed, dict):
        parsed = {}
        if not llm_fallback_reason:
            llm_fallback_reason = "invalid_payload_type"

    raw_tasks = parsed.get("task_list")
    normalised_tasks: list[dict] = []
    if isinstance(raw_tasks, list):
        for item in raw_tasks:
            if not isinstance(item, dict):
                continue
            trigger = str(item.get("trigger") or "").strip()
            impairment = str(item.get("impairment") or "").strip()
            task = str(item.get("task") or "").strip()
            priority = str(item.get("priority") or "").strip().lower()
            entry: dict[str, str] = {}
            if trigger:
                entry["trigger"] = trigger
            if impairment:
                entry["impairment"] = impairment
            if task:
                entry["task"] = task
            if priority in {"high", "medium", "low"}:
                entry["priority"] = priority
            if entry:
                normalised_tasks.append(entry)
    if not normalised_tasks:
        normalised_tasks = fallback_tasks
        if not llm_fallback_reason:
            llm_fallback_reason = "empty_task_list"

    contact_hint_value = parsed.get("contact_hint")
    contact_hint = None
    if contact_hint_value not in (None, ""):
        text_contact = str(contact_hint_value).strip()
        if text_contact:
            contact_hint = text_contact

    parsed = {
        "summary": str(parsed.get("summary") or "").strip(),
        "task_list": normalised_tasks,
        "contact_hint": contact_hint,
    }

    try:
        await _maybe_await(
            log_session.log_event(
                BOT_NAME,
                sid,
                {
                    "type": "admin_task_bundle",
                    "persona": persona,
                    "io_mode": io_mode,
                    "fallback_used": bool(llm_fallback_reason),
                    "fallback_reason": llm_fallback_reason,
                    "data": parsed,
                },
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
                source="ws",
            )
        )
    except Exception:
        pass

    to_addr = os.getenv("NEUROTRUST_TASK_EMAIL_TO") or os.getenv("PSD_TASK_EMAIL_TO")
    if not to_addr:
        log.warning(
            "NeuroTrust task email skipped (no recipient configured)",
            extra={"sid": sid},
        )
        try:
            await _maybe_await(
                log_session.log_event(
                    BOT_NAME,
                    sid,
                    {
                        "type": "task_email",
                        "sent": False,
                        "reason": "missing_to_addr",
                    },
                    persona=persona,
                    io_mode=io_mode,
                    user_id=user_id,
                    source="ws",
                )
            )
        except Exception:
            pass
        return

    subject = f"NeuroTrust PSD Evaluation – Session {sid}"
    lines = [
        f"Session: {sid}",
        f"Persona: {persona}",
        f"IO mode: {io_mode}",
        f"User ID: {user_id or '-'}",
        "",
        "Dialogue transcript:",
        full_dialogue.strip() or "(no dialogue captured)",
        "",
        "Task list:",
    ]
    tasks = parsed.get("task_list") or []
    if tasks:
        for item in tasks:
            trigger = str(item.get("trigger") or "").strip()
            impairment = str(item.get("impairment") or "").strip()
            task = str(item.get("task") or "").strip()
            priority = str(item.get("priority") or "").strip()
            parts = [f"- Trigger: {trigger}"] if trigger else ["- Task"]
            if impairment:
                parts.append(f"  Impairment: {impairment}")
            if task:
                parts.append(f"  PSD action: {task}")
            if priority:
                parts.append(f"  Priority: {priority}")
            lines.extend(parts)
    else:
        lines.append("- (no tasks generated)")
    if parsed.get("contact_hint"):
        lines.extend(["", f"Contact hint: {parsed.get('contact_hint')}"])

    send_ok = False
    email_error_reason: str | None = None
    try:
        send_ok = bool(
            send_email(
                subject=subject,
                body="\n".join(lines),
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
            email_error_reason = "send_email_false"
    except Exception as exc:
        email_error_reason = f"exception:{exc.__class__.__name__}"
        log.exception("Failed to send NeuroTrust task bundle email for sid=%s", sid)

    try:
        payload: Dict[str, Any] = {
            "type": "task_email",
            "sent": bool(send_ok),
            "to": to_addr,
        }
        if not send_ok and email_error_reason:
            payload["reason"] = email_error_reason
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
    log.info(
        "NeuroTrust task email attempted",
        extra={"sid": sid, "sent": bool(send_ok), "to": to_addr},
    )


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
    """Send closing line, log completion + final task bundle, and close the socket."""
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
        # Ensure one definitive admin bundle at completion.
        await _log_task_bundle(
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
        log.exception("Failed to persist completion bundle for NeuroTrust (sid=%s)", sid)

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
                    await ws.send_json(
                        {"type": "diagnostic", "stage": "ws", "level": "error", "detail": str(exc)}
                    )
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

            handled, intent = await COMMONS.handle_probe(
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
                # Keep the model in continuous flow: never repeat the greeting after turn 1.
                memory_sections = list(memory_sections or [])
                memory_sections.append(
                    "Session continuity: You already greeted the user at session start. Do not repeat greetings or re-openings; continue the ongoing assessment flow with concise follow-ups only."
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

            prefill_messages = None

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
                prefill_messages=prefill_messages,
                auto_retrieve=False,
            )
            if bot_text:
                memory.add_turn(filtered_text, bot_text)
                completion_state = await _evaluate_turn_completion_state(
                    turn_index=turn_index,
                    user_text=filtered_text,
                    assistant_text=bot_text,
                )
                await _emit_turn_completion_state(
                    sid=sid,
                    state=completion_state,
                    user_id=user_id,
                )
                if completion_state.get("end_session"):
                    try:
                        await _maybe_await(
                            log_session.log_event(
                                BOT_NAME,
                                sid,
                                {
                                    "type": "completion_trigger",
                                    "reasons": completion_state.get("reasons") or [],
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
                    signals = completion_state.get("signals") if isinstance(completion_state, dict) else {}
                    bot_closing_line = bool((signals or {}).get("bot_closing_line")) if isinstance(signals, dict) else False
                    # If the closing line was already spoken, avoid repeating it.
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
