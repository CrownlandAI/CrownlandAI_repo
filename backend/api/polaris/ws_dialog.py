from __future__ import annotations

import json
import logging
import uuid
import importlib
import inspect
import re
from typing import Callable, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.ethics import embedding_guard
from backend.core.response import generate_response
from backend.core.tts import generate_tts_audio_for_persona
from backend.core.fallback import load_fallback
from backend.core.memory import log_turn
from backend.core import refusals
from scripts import log_session

ws_router_dialog = APIRouter()
BOT_NAME = "polaris"
POLARIS_PERSONA = "polaris"
IO_MODE = "voice"
log = logging.getLogger("crownland.polaris.dialog")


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

    user_id = ws.headers.get("X-User-ID") or ws.query_params.get("user")
    await ws.send_json({"type": "ready", "sid": sid})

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
            refusal_text = refusals.friendly_refusal_text(POLARIS_PERSONA)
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

        try:
            text_response = generate_response(
                filtered_text,
                POLARIS_PERSONA,
                grounding=None,
                mode=IO_MODE,
                session_id=sid,
                bot=BOT_NAME,
            )
        except Exception as gen_err:
            log.warning("[Polaris] generate_response failed (%s) – echo user text", gen_err)
            text_response = filtered_text

        if isinstance(text_response, dict):
            payload = _jsonable(text_response)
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

        payload = {"type": "response_text", "persona": POLARIS_PERSONA, "text": text_response}
        await ws.send_json(payload)
        await _maybe_await(log_session.log_bot_response(
            BOT_NAME,
            sid,
            {"format": "text", "data": payload},
            source="ws",
            user_id=user_id,
            persona=POLARIS_PERSONA,
            io_mode=IO_MODE,
        ))

        audio_bytes = generate_tts_audio_for_persona(text_response, POLARIS_PERSONA)
        used_fallback = False

        if audio_bytes:
            await ws.send_bytes(audio_bytes)
        else:
            await ws.send_json({
                "type": "diagnostic",
                "stage": "tts",
                "level": "error",
                "detail": "no_audio_from_tts",
                "persona": POLARIS_PERSONA,
            })
            fallback_audio = load_fallback(POLARIS_PERSONA)
            if fallback_audio:
                used_fallback = True
                audio_bytes = fallback_audio
                await ws.send_bytes(fallback_audio)
            else:
                await ws.send_json({
                    "type": "diagnostic",
                    "stage": "tts",
                    "level": "error",
                    "detail": "no_fallback_audio",
                    "persona": POLARIS_PERSONA,
                })

        await _maybe_await(log_session.log_event(
            BOT_NAME,
            sid,
            {
                "name": "bot_audio",
                "content_type": "audio" if (audio_bytes and not used_fallback) else ("fallback" if audio_bytes else "missing"),
                "bytes": len(audio_bytes) if audio_bytes else 0,
            },
            persona=POLARIS_PERSONA,
            io_mode=IO_MODE,
            source="ws",
        ))

        await _maybe_await(log_turn(
            session_id=sid,
            input_text=filtered_text,
            persona=POLARIS_PERSONA,
            fallback_used=used_fallback,
            audio_bytes=audio_bytes if audio_bytes else None,
            user_id=user_id,
        ))
