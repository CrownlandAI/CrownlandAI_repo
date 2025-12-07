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
from scripts import log_session
from backend.api.dialog_common import BotDialogCommon

ws_router_dialog = APIRouter()
BOT_NAME = "neurotrust"
NEUROTRUST_PERSONA = "neurotrust"
IO_MODE = "voice"
log = logging.getLogger("crownland.neurotrust.dialog")
SESSION_MEMORIES: Dict[str, SessionMemory] = {}
COMMONS = BotDialogCommon(BOT_NAME, logger=log)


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
                log_session.start(sid, NEUROTRUST_PERSONA, IO_MODE, user_id=user_id, source="ws")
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
            ws.state.interrupt_requested = False

            bot_text = await handle_voice_turn(
                ws,
                bot_name=BOT_NAME,
                persona=NEUROTRUST_PERSONA,
                filtered_text=filtered_text,
                grounding=None,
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
            )
            if bot_text:
                memory.add_turn(filtered_text, bot_text)
    finally:
        SESSION_MEMORIES.pop(sid, None)
