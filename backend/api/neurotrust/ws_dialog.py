from __future__ import annotations

import asyncio
import logging
import uuid
import os
import json
from typing import Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.guards.ethics import embedding_guard
from backend.core.llm.response import generate_response
from backend.core.memory import log_turn
from backend.api.voice_stream_handler import handle_voice_turn
from backend.core.session_memory import SessionMemory, build_memory_sections
from backend.api.neurotrust.rag import build_neurotrust_grounding
from backend.core.notifications.emailer import send_email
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
    try:
        summary = memory.summary_text()
        recent = memory.format_recent_dialogue(persona, limit=3)
        context_sections = build_memory_sections(memory, persona, recent_limit=3)

        def _fallback_tasks() -> list[dict]:
            """
            Best-effort heuristic tasks if the LLM reply is missing or unparsable.
            Keeps it minimal and legal/functional.
            """
            text = " ".join([summary or "", recent or ""]).lower()
            tasks: list[dict] = []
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
                        "impairment": "struggles to speak/communicate when anxious",
                        "task": "PSD nudges/interrupts to cue grounding and steady breathing",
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
        admin_prompt = "\n\n".join(prompt_parts)

        def _compute():
            return generate_response(
                admin_prompt,
                persona,
                grounding=context_sections,
                mode="text",
                # Avoid logging the admin prompt into the user’s session log.
                session_id=None,
                bot=BOT_NAME,
                temperature=0.2,
            )

        raw = await asyncio.to_thread(_compute)
        parsed = _extract_json_block(raw) if isinstance(raw, str) else {}
        if not parsed:
            parsed = {
                "summary": summary or "",
                "task_list": _fallback_tasks(),
                "contact_hint": None,
            }
        if "task_list" not in parsed or not isinstance(parsed.get("task_list"), list):
            parsed["task_list"] = _fallback_tasks()
        if "summary" not in parsed:
            parsed["summary"] = summary or ""
        if "contact_hint" not in parsed:
            parsed["contact_hint"] = None
        await log_session.log_event(
            BOT_NAME,
            sid,
            {
                "type": "admin_task_bundle",
                "persona": persona,
                "io_mode": io_mode,
                "data": parsed,
            },
            persona=persona,
            io_mode=io_mode,
            user_id=user_id,
            source="ws",
        )
        try:
            to_addr = os.getenv("NEUROTRUST_TASK_EMAIL_TO") or os.getenv("PSD_TASK_EMAIL_TO")
            if to_addr:
                subject = f"NeuroTrust PSD Evaluation – Session {sid}"
                lines = [
                    f"Session: {sid}",
                    f"Persona: {persona}",
                    f"IO mode: {io_mode}",
                    f"User ID: {user_id or '-'}",
                    "",
                    "Summary:",
                    parsed.get("summary") or "(none)",
                    "",
                    "Task list:",
                ]
                tasks = parsed.get("task_list") or []
                if tasks:
                    for t in tasks:
                        trigger = (t.get("trigger") or "").strip()
                        impairment = (t.get("impairment") or "").strip()
                        task = (t.get("task") or "").strip()
                        priority = (t.get("priority") or "").strip()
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
                contact = parsed.get("contact_hint")
                if contact:
                    lines.extend(["", f"Contact hint: {contact}"])
                body = "\n".join(lines)
                send_ok = send_email(
                    subject=subject,
                    body=body,
                    to_addrs=[to_addr],
                    from_addr=os.getenv("NEUROTRUST_TASK_EMAIL_FROM") or os.getenv("SMTP_FROM"),
                    smtp_host=os.getenv("SMTP_HOST"),
                    smtp_port=int(os.getenv("SMTP_PORT", "587") or 587),
                    smtp_user=os.getenv("SMTP_USER"),
                    smtp_password=os.getenv("SMTP_PASSWORD") or os.getenv("SMTP_PASS"),
                    use_starttls=True,
                )
                try:
                    await log_session.log_event(
                        BOT_NAME,
                        sid,
                        {
                            "type": "task_email",
                            "sent": bool(send_ok),
                            "to": to_addr,
                        },
                        persona=persona,
                        io_mode=io_mode,
                        user_id=user_id,
                        source="ws",
                    )
                except Exception:
                    pass
                log.info(
                    "NeuroTrust task email attempted",
                    extra={"sid": sid, "sent": bool(send_ok), "to": to_addr},
                )
            else:
                log.warning(
                    "NeuroTrust task email skipped (no recipient configured)",
                    extra={"sid": sid},
                )
                try:
                    await log_session.log_event(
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
                except Exception:
                    pass
        except Exception:
            log.exception("Failed to send NeuroTrust task bundle email for sid=%s", sid)
    except Exception:
        log.exception("Failed to log NeuroTrust task bundle")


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
        await log_session.log_event(
            BOT_NAME,
            sid,
            {"type": "session_completed"},
            persona=persona,
            io_mode=io_mode,
            user_id=user_id,
            source="ws",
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

    try:
        while True:
            try:
                message = await ws.receive()
            except WebSocketDisconnect:
                log.warning("NeuroTrust WS disconnected (sid=%s)", getattr(ws.state, "sid", "n/a"))
                break
            except Exception as exc:
                log.exception("NeuroTrust WS receive failed (sid=%s)", getattr(ws.state, "sid", "n/a"))
                try:
                    await ws.send_json(
                        {"type": "diagnostic", "stage": "ws", "level": "error", "detail": str(exc)}
                    )
                finally:
                    break

            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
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
                    await log_session.log_event(
                        BOT_NAME,
                        sid,
                        {"type": "interrupt", "origin": reason, "source": "client"},
                        persona=NEUROTRUST_PERSONA,
                        io_mode=IO_MODE,
                    )
                except Exception:
                    pass
                continue
            if payload_type in {"complete", "finalise", "finalize", "end"}:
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
                await log_session.log_event(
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
                # We now log the final task bundle on explicit completion to reduce noise.
                lower_text = bot_text.lower()
                closing_detected = NEUROTRUST_CLOSING_LINE.lower() in lower_text
                if not closing_detected:
                    # Fallback detection: allow minor wording drift as long as follow-up-by-email and be-in-touch are present.
                    if ("follow up" in lower_text and "email" in lower_text and "be in touch" in lower_text):
                        closing_detected = True
                limit_reached = bool(AUTO_FINALISE_TURN_LIMIT and turn_index >= AUTO_FINALISE_TURN_LIMIT)
                if closing_detected or limit_reached:
                    # If the closing line was already spoken, avoid repeating it.
                    await _finalise_session(
                        ws,
                        sid=sid,
                        memory=memory,
                        user_id=user_id,
                        persona=NEUROTRUST_PERSONA,
                        io_mode=IO_MODE,
                        send_closing_line=not closing_detected,
                    )
                    break
    finally:
        SESSION_MEMORIES.pop(sid, None)
