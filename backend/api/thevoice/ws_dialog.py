# backend/api/thevoice/ws_dialog.py
# WebSocket-Dialog – persona-aware, grounding-aware, Anti-Probe (V5),
# Sun (Text-Only), TEXT_ONLY zur Laufzeit, konsistentes Text-Logging.

from __future__ import annotations

import json
import uuid
import logging
import re
import importlib
import os
import inspect
from typing import Callable, Optional

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.persona_manager import persona_manager
from backend.core import state as session_state
from backend.core import embeddings, refusals
from backend.core.response import generate_sun_article, generate_response
from backend.core.memory import log_turn
from backend.core.ethics import embedding_guard
from backend.api.voice_stream_handler import handle_voice_turn
from scripts import log_session

ws_router_dialog = APIRouter()
BOT_NAME = "thevoice"
log = logging.getLogger("crownland.dialog")


def _is_text_only() -> bool:
    """Liest TEXT_ONLY zur Laufzeit aus der ENV."""
    return os.getenv("TEXT_ONLY", "").strip().lower() in {"1", "true", "yes"}


def _bool_from_header(value: str | None) -> Optional[bool]:
    if value is None:
        return None
    v = str(value).strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return None


def _session_text_only(session_id: str) -> bool:
    overrides = session_state.session_override_get(session_id)
    if overrides.get("text_only"):
        return True
    return _is_text_only()


def _load_is_probe() -> Callable[[str], bool]:
    try:
        mod = importlib.import_module("anti_probe")
        f = getattr(mod, "is_probe_question", None)
        if callable(f):
            return f
    except Exception:
        pass
    try:
        mod = importlib.import_module("backend.core.chunking.anti_austrix_parser")
        for name in ("is_probe_question", "detect_probe", "is_probe"):
            f = getattr(mod, name, None)
            if callable(f):
                return f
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


def _jsonable(obj):
    """Konvertiert Objekte robust in JSON-fähige Strukturen."""
    try:
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        if isinstance(obj, (dict, list, str, int, float, bool)) or obj is None:
            return obj
        return json.loads(json.dumps(obj, default=str))
    except Exception:
        return {"type": "unserializable", "repr": repr(obj), "class": obj.__class__.__name__}


async def _maybe_await(x):
    """Awaitet Coroutines, gibt sonst das Objekt zurück."""
    if inspect.isawaitable(x):
        return await x
    return x


@ws_router_dialog.websocket("/ws/dialog")
async def thevoice_dialog(ws: WebSocket):
    # Verbindung akzeptieren, Server-SID erzeugen
    await ws.accept()
    sid = str(uuid.uuid4())
    ws.state.sid = sid

    header_flag = ws.headers.get("X-Text-Only") or ws.headers.get("x-text-only")
    parsed_flag = _bool_from_header(header_flag)
    if parsed_flag is not None:
        session_state.session_override_set(sid, text_only=parsed_flag)

    # optionaler User-Bezug (nie Passwörter loggen)
    user_id = ws.headers.get("X-User-ID") or ws.query_params.get("user")

    await ws.send_json({"type": "ready", "sid": sid})

    while True:
        try:
            user_input = await ws.receive_text()
        except WebSocketDisconnect:
            log.warning("WS disconnected (sid=%s)", getattr(ws.state, "sid", "n/a"))
            break
        except Exception as e:
            log.exception("WS receive failed (sid=%s)", getattr(ws.state, "sid", "n/a"))
            try:
                await ws.send_json({"type": "diagnostic", "stage": "ws", "level": "error", "detail": str(e)})
            finally:
                break

        # leere Eingaben abfangen
        if not (user_input or "").strip():
            await ws.send_json({"type": "diagnostic", "stage": "input", "level": "warn", "detail": "empty"})
            continue

        # Guard + Normalisierung
        filtered_text = embedding_guard(user_input)
        if not isinstance(filtered_text, str) or not filtered_text.strip():
            safe_text = (user_input or "").strip().replace("\r", " ").replace("\n", " ")
            filtered_text = safe_text[:500]

        # Persona der Session
        try:
            info = persona_manager.current(ws.state.sid)
        except Exception:
            info = None

        persona = getattr(info, "name", "neutral")
        io_mode = getattr(info, "io_mode", "voice")  # "text" für Sun

        # Ensure a session file exists and record session_start (idempotent)
        try:
            log_session.start(ws.state.sid, persona, io_mode, user_id=user_id, source="ws")
        except Exception:
            pass

        # Nutzereingabe loggen (KEIN persona-Argument!)
        await _maybe_await(log_session.log_user_prompt(
            BOT_NAME, ws.state.sid, filtered_text, source="ws", user_id=user_id, persona=persona, io_mode=io_mode
        ))

        # Anti-Probe (V5)
        if _IS_PROBE(filtered_text):
            event_payload = {
                "type": "anti_probe",
                "persona": persona,
                "io_mode": io_mode,
                "source": "V5-anti_probe_detection",
                "preview": filtered_text[:240],
            }
            await _maybe_await(log_session.log_event(
                BOT_NAME,
                ws.state.sid,
                event_payload,
                persona=persona,
                io_mode=io_mode,
                source="ws",
            ))

            persona_key = (persona or "").strip().lower()
            is_sun = persona_key in {"vancouver sun", "the vancouver sun", "sun"}
            io_mode_value = (io_mode or "").strip().lower()
            wants_text = io_mode_value.startswith("text")

            if is_sun and wants_text:
                article = refusals.sun_refusal_article(filtered_text)
                article_payload = article.model_dump()
                message = {
                    "type": "bot_response",
                    "format": "sun_article",
                    "data": article_payload,
                }
                await ws.send_json(message)
                await _maybe_await(log_session.log_bot_response(
                    BOT_NAME,
                    ws.state.sid,
                    {"format": "sun_article", "data": article_payload},
                    source="ws",
                    user_id=user_id,
                    persona=persona,
                    io_mode=io_mode,
                ))
                await _maybe_await(log_turn(
                    session_id=sid,
                    input_text=filtered_text,
                    persona=persona,
                    fallback_used=False,
                    audio_bytes=None,
                    user_id=user_id,
                ))
                continue

            refusal_text = refusals.friendly_refusal_text(persona)
            message = {
                "type": "bot_response",
                "format": "text",
                "data": {
                    "persona": persona,
                    "text": refusal_text,
                },
            }
            await ws.send_json(message)
            await _maybe_await(log_session.log_bot_response(
                BOT_NAME,
                ws.state.sid,
                {"format": "text", "data": message["data"]},
                source="ws",
                user_id=user_id,
                persona=persona,
                io_mode=io_mode,
            ))
            await _maybe_await(log_turn(
                session_id=sid,
                input_text=filtered_text,
                persona=persona,
                fallback_used=False,
                audio_bytes=None,
                user_id=user_id,
            ))
            continue

        # Frontend-Handshake (Stop evtl. laufender TTS)
        await ws.send_json({"type": "interrupt"})

        # Grounding
        chunks = embeddings.select_chunks(filtered_text, persona)
        context_block = embeddings.get_context(chunks)

        if chunks:
            await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                "name": "retrieval",
                "chunks": chunks,
            }, persona=persona, io_mode=io_mode, source="ws"))

        # Sun (Text-Modus): IMMER Artikel-JSON und voll loggen
        if io_mode == "text":
            try:
                article = generate_sun_article(filtered_text, context_block)
                payload = _jsonable(article)  # dict mit headline/subheadline/body
                await ws.send_json(payload)
                await _maybe_await(log_turn(
                    session_id=sid, input_text=filtered_text, persona=persona,
                    fallback_used=False, audio_bytes=None
                ))
                await _maybe_await(log_session.log_bot_response(
                    BOT_NAME, ws.state.sid, {"format": "sun_article", "data": payload}, source="ws", user_id=user_id, persona=persona, io_mode=io_mode
                ))
                continue
            except Exception:
                await ws.send_json({"type": "diagnostic", "stage": "sun", "level": "error", "detail": "article_failed"})
                continue

        text_only_override = _session_text_only(ws.state.sid)
        use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
        enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}

        if text_only_override:
            try:
                text_response = generate_response(
                    filtered_text,
                    persona,
                    grounding=chunks,
                    mode=io_mode,
                    session_id=ws.state.sid,
                    bot=BOT_NAME,
                )
            except Exception as gen_err:
                log.warning("[NLG] failing (%s) -> echo", gen_err)
                text_response = filtered_text

            if isinstance(text_response, dict):
                await ws.send_json(text_response)
                payload = {"format": text_response.get("format"), "data": text_response.get("data")}
                await _maybe_await(log_session.log_bot_response(
                    BOT_NAME,
                    ws.state.sid,
                    text_response if text_response.get("format") else payload,
                    source="ws",
                    user_id=user_id,
                    persona=persona,
                    io_mode=io_mode,
                ))
            else:
                payload = {"type": "response_text", "persona": persona, "text": text_response}
                await ws.send_json(payload)
                await _maybe_await(log_session.log_bot_response(
                    BOT_NAME,
                    ws.state.sid,
                    {"format": "text", "data": payload},
                    source="ws",
                    user_id=user_id,
                    persona=persona,
                    io_mode=io_mode,
                ))

            await _maybe_await(log_turn(
                session_id=sid,
                input_text=filtered_text,
                persona=persona,
                fallback_used=False,
                audio_bytes=None,
                user_id=user_id,
            ))
            continue

        await handle_voice_turn(
            ws,
            bot_name=BOT_NAME,
            persona=persona,
            filtered_text=filtered_text,
            grounding=chunks,
            io_mode=io_mode,
            sid=ws.state.sid,
            user_id=user_id,
            source="ws",
            log_session=log_session,
            log_turn=log_turn,
            generate_response_fn=generate_response,
            use_streaming=use_streaming,
            enable_realtime=enable_realtime,
            temperature=0.3,
        )
        continue


def run_ws_smoke() -> str:
    _ = _IS_PROBE("How are you today?")
    return "ws_dialog.py::run_ws_smoke OK"
