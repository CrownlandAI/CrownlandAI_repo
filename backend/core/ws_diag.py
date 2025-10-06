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
from typing import Callable

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.persona_manager import persona_manager
from backend.core import embeddings
from backend.core.response import generate_sun_article, generate_response
from backend.core.replay import store_prompt
from backend.core.fallback import load_fallback
from backend.core.memory import log_turn
from backend.core.ethics import embedding_guard
from backend.core.tts import generate_tts_audio_for_persona
from scripts import log_session

ws_router_dialog = APIRouter()
BOT_NAME = "thevoice"
log = logging.getLogger("crownland.dialog")


def _is_text_only() -> bool:
    """Liest TEXT_ONLY zur Laufzeit aus der ENV."""
    return os.getenv("TEXT_ONLY", "").strip().lower() in {"1", "true", "yes"}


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
        store_prompt(filtered_text)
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

        # Nutzereingabe loggen
        await _maybe_await(log_session.log_user_prompt(
            BOT_NAME, ws.state.sid, filtered_text, source="voice", user_id=user_id
        ))

        # Anti-Probe (V5)
        if _IS_PROBE(filtered_text):
            await ws.send_json({
                "type": "anti_probe_response",
                "message": "This request matches a known anti-probe pattern. No content will be generated.",
                "source": "V5-anti_probe_detection"
            })
            continue

        # Frontend-Handshake (Stop evtl. laufender TTS)
        await ws.send_json({"type": "interrupt"})

        # Grounding
        chunks = embeddings.select_chunks(filtered_text, persona)
        context_block = embeddings.get_context(chunks)

        if chunks:
            await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                "timestamp": ws.state.sid,
                "type": "retrieved_chunks",
                "persona": persona,
                "chunks": chunks
            }))

        # Sun (Text-Modus): IMMER Artikel-JSON und voll loggen
        if io_mode == "text":
            try:
                article = generate_sun_article(filtered_text, context_block)
                payload = _jsonable(article)  # dict mit headline/subheadline/body
                await ws.send_json(payload)
                await _maybe_await(log_turn(
                    session_id=sid, input_text=filtered_text, persona=persona,
                    fallback_used=False, audio_bytes=None, user_id=user_id
                ))
                await _maybe_await(log_session.log_bot_response(
                    BOT_NAME, ws.state.sid, payload, source="text", user_id=user_id
                ))
                continue
            except Exception:
                await ws.send_json({"type": "diagnostic", "stage": "sun", "level": "error", "detail": "article_failed"})
                continue

        # Non-Sun: NLG → Text erzeugen
        try:
            text_response = generate_response(filtered_text, persona, grounding=chunks)
        except Exception as gen_err:
            log.warning("[NLG] failing (%s) -> echo", gen_err)
            text_response = filtered_text

        # Immer Text-Payload (auch wenn später Audio kommt)
        payload = {"type": "response_text", "persona": persona, "text": text_response}

        # TEXT-ONLY zur Laufzeit prüfen: Text senden + loggen, KEIN TTS
        if _is_text_only():
            await ws.send_json(payload)
            await _maybe_await(log_turn(
                session_id=sid, input_text=filtered_text, persona=persona,
                fallback_used=False, audio_bytes=None, user_id=user_id
            ))
            await _maybe_await(log_session.log_bot_response(
                BOT_NAME, ws.state.sid, payload, source="text", user_id=user_id
            ))
            continue

        # Voice-Modus: Text zuerst loggen (voll), dann Audio
        await _maybe_await(log_session.log_bot_response(
            BOT_NAME, ws.state.sid, payload, source="voice", user_id=user_id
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
            "timestamp": sid,
            "type": "bot_response",
            "source": "voice",
            "content_type": "audio" if audio else "fallback",
            "bytes": len(audio) if audio else 0
        }))

        await _maybe_await(log_turn(
            session_id=sid, input_text=filtered_text, persona=persona,
            fallback_used=used_fallback, audio_bytes=audio if audio else None, user_id=user_id
        ))


def run_ws_smoke() -> str:
    _ = _IS_PROBE("How are you today?")
    return "ws_dialog.py::run_ws_smoke OK"
