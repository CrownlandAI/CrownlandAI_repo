# backend/api/thevoice/ws_stream.py
import logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.persona_manager import get_active_persona
from backend.core.replay import store_prompt
from backend.core.fallback import load_fallback
from backend.core.memory import log_turn
from backend.core.ethics import embedding_guard
from backend.core.tts import generate_tts_audio_for_persona
from backend.core.auth_django import get_user_id_from_websocket
from scripts import log_session

ws_router_stream = APIRouter()
BOT_NAME = "thevoice"
logger = logging.getLogger("crownland.ws")


@ws_router_stream.websocket("/ws/stream")
async def stream(ws: WebSocket):
    # Auth required via Django session cookie
    user_id = get_user_id_from_websocket(ws)
    await ws.accept()
    if not user_id:
        try:
            await ws.send_text("AUTH REQUIRED — Please sign in.")
        finally:
            await ws.close(code=1008)
        return
    try:
        await ws.send_text("👂 Ready for input...")
        data = await ws.receive_text()
        user_input = (data or "").strip()
        if not user_input:
            await ws.send_text("HOLD — Empty input received")
            await ws.close()
            return

        # Für Stream-Fall ohne echte Session-ID: "__process__"
        persona_info = get_active_persona("__process__")
        persona = persona_info.name
        logger.info(f"[WS] Active persona: {persona}")
        # Telemetry: persona info
        try:
            log_session.log_event(BOT_NAME, BOT_NAME, {
                "type": "persona_selected",
                "persona": persona,
                "io_mode": persona_info.io_mode,
                "voice_id": persona_info.voice_id,
            })
        except Exception:
            pass

        filtered_text = embedding_guard(user_input)
        # Telemetry: input guard
        try:
            log_session.log_event(BOT_NAME, BOT_NAME, {
                "type": "input_guard",
                "raw_chars": len(user_input or ""),
                "clean_chars": len(filtered_text or ""),
                "changed": (user_input or "") != (filtered_text or ""),
                "raw_preview": (user_input or "")[:240],
                "clean_preview": (filtered_text or "")[:240],
            })
        except Exception:
            pass
        store_prompt(filtered_text, session_id=BOT_NAME, persona=persona)

        # Persona → Voice-ID erfolgt intern
        audio_data = generate_tts_audio_for_persona(filtered_text, persona)
        used_fallback = False
        if not audio_data or len(audio_data) < 2000:
            logger.warning("[TTS] ❌ TTS failed – using fallback")
            audio_data = load_fallback(persona)
            used_fallback = True

        if not audio_data:
            await ws.send_text("HOLD — No audio generated or fallback failed")
            await ws.close()
            return

        await ws.send_bytes(audio_data)
        log_turn(
            session_id=BOT_NAME,
            input_text=filtered_text,
            persona=persona,
            fallback_used=used_fallback,
            audio_bytes=audio_data,
        )
        # Best-effort: log into session logs (and Django bridge)
        try:
            from scripts import log_session
            log_session.log_user_prompt(BOT_NAME, BOT_NAME, filtered_text, source="voice", persona=persona, django_user_id=user_id)
            log_session.log_bot_response(BOT_NAME, BOT_NAME, audio_data, source="voice", persona=persona, django_user_id=user_id)
        except Exception:
            pass
        await ws.close()

    except WebSocketDisconnect:
        logger.warning("[WS] Disconnected")
    except Exception as e:
        logger.error(f"[WS] Exception: {e}")
        try:
            await ws.send_text(f"HOLD — Internal error: {str(e)}")
        finally:
            await ws.close()
