# backend/api/thevoice/ws_dialog.py
# WebSocket-Dialog – persona-aware, grounding-aware, Anti-Probe (V5),
# Sun (Text-Only), TEXT_ONLY (zur Laufzeit), konsistentes Text-Logging.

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

from backend.core.persona import persona_manager
from backend.core.persona import session as session_state
from backend.core import embeddings
from backend.core.guards import friendly_refusal_text, sun_refusal_article
from backend.core.llm.response import generate_sun_article, generate_response
from backend.core.fallback import load_fallback
from backend.core.memory import log_turn
from backend.core.guards.ethics import embedding_guard
from backend.core.tts import generate_tts_audio_for_persona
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
    # akzeptiere Verbindung und setze Server-Session-ID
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
        guard_result = embedding_guard(user_input, bot=BOT_NAME)
        filtered_text = guard_result.text
        if guard_result.is_empty:
            safe_text = (user_input or "").strip().replace("\r", " ").replace("\n", " ")
            filtered_text = safe_text[:500]

        # Persona der Session
        try:
            info = persona_manager.current(ws.state.sid, bot=BOT_NAME)
        except Exception:
            info = None

        persona = getattr(info, "name", "neutral")
        io_mode = getattr(info, "io_mode", "voice")  # "text" für Sun

        # Ensure a session file exists and record session_start (idempotent)
        try:
            log_session.start(ws.state.sid, persona, io_mode, user_id=user_id, source="ws", bot=BOT_NAME)
        except Exception:
            pass

        # Nutzereingabe loggen
        await _maybe_await(log_session.log_user_prompt(
            BOT_NAME, ws.state.sid, filtered_text, source="ws", user_id=user_id, persona=persona, io_mode=io_mode
        ))
        guard_event = guard_result.input_event_payload()
        guard_event.update({"probe": guard_result.is_probe})
        await _maybe_await(
            log_session.log_event(
                BOT_NAME,
                ws.state.sid,
                guard_event,
                persona=persona,
                io_mode=io_mode,
                source="ws",
            )
        )

        # Anti-Probe (V5)
        is_probe = guard_result.is_probe or _IS_PROBE(filtered_text)
        if is_probe:
            event_payload = {
                "type": "anti_probe",
                "persona": persona,
                "io_mode": io_mode,
                "source": "V5-anti_probe_detection",
                "preview": filtered_text[:240],
            }
            if guard_result.probe:
                event_payload.update(guard_result.probe.to_event_payload())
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
                article = sun_refusal_article(filtered_text)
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
                    bot=BOT_NAME,
                ))
                continue

            refusal_text = friendly_refusal_text(persona)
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
                bot=BOT_NAME,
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
                "chunks": chunks
            }, persona=persona, io_mode=io_mode, source="ws"))

        # Sun (Text-Modus): IMMER Artikel-JSON und voll loggen
        if io_mode == "text":
            try:
                article = generate_sun_article(filtered_text, context_block)
                payload = _jsonable(article)  # dict mit headline/subheadline/body
                await ws.send_json(payload)
                await _maybe_await(log_turn(
                    session_id=sid, input_text=filtered_text, persona=persona,
                    fallback_used=False, audio_bytes=None, user_id=user_id, bot=BOT_NAME
                ))
                await _maybe_await(log_session.log_bot_response(
                    BOT_NAME, ws.state.sid, {"format": "sun_article", "data": payload}, source="ws", user_id=user_id, persona=persona, io_mode=io_mode
                ))
                continue
            except Exception:
                await ws.send_json({"type": "diagnostic", "stage": "sun", "level": "error", "detail": "article_failed"})
                continue

        # Non-Sun: NLG → Text erzeugen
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
            resp_format = text_response.get("format")
            data = text_response.get("data")
            payload = {"format": resp_format, "data": data} if resp_format else text_response
            await _maybe_await(log_session.log_bot_response(
                BOT_NAME,
                ws.state.sid,
                payload,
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
                bot=BOT_NAME,
            ))
            continue

        # Immer Text-Payload (auch wenn später Audio kommt)
        payload = {"type": "response_text", "persona": persona, "text": text_response}

        # TEXT-ONLY zur Laufzeit prüfen: Text senden + loggen, KEIN TTS
        if _session_text_only(ws.state.sid):
            await ws.send_json(payload)
            await _maybe_await(log_turn(
                session_id=sid, input_text=filtered_text, persona=persona,
                fallback_used=False, audio_bytes=None, user_id=user_id, bot=BOT_NAME
            ))
            await _maybe_await(log_session.log_bot_response(
                BOT_NAME, ws.state.sid, {"format": "text", "data": payload}, source="ws", user_id=user_id, persona=persona, io_mode=io_mode
            ))
            continue

        # Voice-Modus: Text zuerst loggen (voll), dann Audio
        await _maybe_await(log_session.log_bot_response(
            BOT_NAME, ws.state.sid, {"format": "text", "data": payload}, source="ws", user_id=user_id, persona=persona, io_mode=io_mode
        ))

        audio = generate_tts_audio_for_persona(text_response, persona)
        used_fallback = False

        if audio:
            await ws.send_bytes(audio)
        else:
            await ws.send_json({
                "type": "diagnostic",
                "stage": "tts",
                "level": "error",
                "detail": "no_audio_from_tts",
                "persona": persona
            })
            fb = load_fallback(persona)
            if fb:
                used_fallback = True
                await ws.send_bytes(fb)
            else:
                await ws.send_json({
                    "type": "diagnostic",
                    "stage": "tts",
                    "level": "error",
                    "detail": "no_fallback_audio",
                    "persona": persona
                })

        # Abschluss-Logging des Turns
        await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
            "name": "bot_audio",
            "content_type": "audio" if audio else "fallback",
            "bytes": len(audio) if audio else 0
        }, persona=persona, io_mode=io_mode, source="ws"))

        await _maybe_await(log_turn(
            session_id=sid, input_text=filtered_text, persona=persona,
            fallback_used=used_fallback, audio_bytes=audio if audio else None, user_id=user_id, bot=BOT_NAME
        ))


def run_ws_smoke() -> str:
    _ = embedding_guard("How are you today?", bot=BOT_NAME)
    return "ws_dialog.py::run_ws_smoke OK"
