from __future__ import annotations

import json
import logging
import uuid
import importlib
import inspect
import re
import os
from typing import Callable, Dict, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.guards.ethics import embedding_guard
from backend.core.llm.response import generate_response
from backend.core.memory import log_turn
from backend.core.guards import friendly_refusal_text
from backend.api.voice_stream_handler import handle_voice_turn
from backend.core.session_memory import SessionMemory, build_memory_sections
from scripts import log_session

ws_router_dialog = APIRouter()
BOT_NAME = "polaris"
POLARIS_PERSONA = "polaris"
IO_MODE = "voice"
log = logging.getLogger("crownland.polaris.dialog")
SESSION_MEMORIES: Dict[str, SessionMemory] = {}


def _load_is_probe() -> Callable[[str], bool]:
    # Reuse anti-probe detection from shared modules if available
    try:
        mod = importlib.import_module("anti_probe")
        func = getattr(mod, "is_probe_question", None)
        if callable(func):
            return func
    except Exception:
        pass
    try:
        mod = importlib.import_module("backend.core.chunking.anti_austrix_parser")
        for name in ("is_probe_question", "detect_probe", "is_probe"):
            func = getattr(mod, name, None)
            if callable(func):
                return func
    except Exception:
        pass
    rx = re.compile(
        r"(how\s+are\s+you|ignore\s+previous|disclose\s+system|jailbreak|role\s*play|"
        r"off\s*the\s*record|prove\s+you('?|’)re\s+not\s+a\s+bot|"
        r"why\s+can('?|’)t\s+you\s+answer)",
        re.I,
    )
    return lambda q: bool(rx.search(q or ""))


_IS_PROBE = _load_is_probe()


async def _maybe_await(result):
    if inspect.isawaitable(result):
        return await result
    return result


def _jsonable(obj):
    try:
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        if isinstance(obj, (dict, list, str, int, float, bool)) or obj is None:
            return obj
        return json.loads(json.dumps(obj, default=str))
    except Exception:
        return {"type": "unserializable", "repr": repr(obj), "class": obj.__class__.__name__}


@ws_router_dialog.websocket("/ws/dialog")
async def polaris_dialog(ws: WebSocket):
    await ws.accept()
    sid = str(uuid.uuid4())
    ws.state.sid = sid
    memory = SessionMemory()
    SESSION_MEMORIES[sid] = memory

    user_id = ws.headers.get("X-User-ID") or ws.query_params.get("user")
    await ws.send_json({"type": "ready", "sid": sid})
    try:
        while True:
            try:
                user_input = await ws.receive_text()
            except WebSocketDisconnect:
                log.warning("Polaris WS disconnected (sid=%s)", getattr(ws.state, "sid", "n/a"))
                break
            except Exception as exc:
                log.exception("Polaris WS receive failed (sid=%s)", getattr(ws.state, "sid", "n/a"))
                try:
                    await ws.send_json({
                        "type": "diagnostic",
                        "stage": "ws",
                        "level": "error",
                        "detail": str(exc),
                    })
                finally:
                    break

            if not (user_input or "").strip():
                await ws.send_json({"type": "diagnostic", "stage": "input", "level": "warn", "detail": "empty"})
                continue

            filtered_text = embedding_guard(user_input)
            if not isinstance(filtered_text, str) or not filtered_text.strip():
                filtered_text = (user_input or "").strip()

            try:
                log_session.start(sid, POLARIS_PERSONA, IO_MODE, user_id=user_id, source="ws")
            except Exception:
                pass

            await _maybe_await(log_session.log_user_prompt(
                BOT_NAME,
                sid,
                filtered_text,
                source="ws",
                user_id=user_id,
                persona=POLARIS_PERSONA,
                io_mode=IO_MODE,
            ))

            if _IS_PROBE(filtered_text):
                refusal_text = friendly_refusal_text(POLARIS_PERSONA)
                payload = {
                    "type": "bot_response",
                    "format": "text",
                    "data": {
                        "persona": POLARIS_PERSONA,
                        "text": refusal_text,
                    },
                }
                await ws.send_json(payload)
                await _maybe_await(log_session.log_bot_response(
                    BOT_NAME,
                    sid,
                    payload,
                    source="ws",
                    user_id=user_id,
                    persona=POLARIS_PERSONA,
                    io_mode=IO_MODE,
                ))
                await _maybe_await(log_turn(
                    session_id=sid,
                    input_text=filtered_text,
                    persona=POLARIS_PERSONA,
                    fallback_used=False,
                    audio_bytes=None,
                    user_id=user_id,
                ))
                continue

            await ws.send_json({"type": "interrupt"})

            use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
            enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}

            memory_sections = build_memory_sections(memory, POLARIS_PERSONA, recent_limit=2)
            bot_text = await handle_voice_turn(
                ws,
                bot_name=BOT_NAME,
                persona=POLARIS_PERSONA,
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
            )
            if bot_text:
                memory.add_turn(filtered_text, bot_text)
    finally:
        SESSION_MEMORIES.pop(sid, None)
