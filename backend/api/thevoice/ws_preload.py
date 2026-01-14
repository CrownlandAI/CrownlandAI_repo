import os, random, logging
from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.persona import get_active_persona
from backend.core.fallback import load_fallback
from backend.core.memory import log_turn

ws_router_preload = APIRouter()  # <- Prefix + Name
BOT_NAME = "thevoice"
PRELOAD_DIR = f"data/preloads/{BOT_NAME}"
logger = logging.getLogger("crownland.preload")


@ws_router_preload.websocket("/ws/preload")  # <- Pfad korrigiert
async def preload(ws: WebSocket):
    await ws.accept()
    try:
        # Für Preload ist keine echte Session-ID vorhanden, also verwenden wir den Default
        persona_info = get_active_persona("__process__")
        persona = persona_info.name

        audio_data = None
        used_fallback = False
        user_input = None

        if os.path.isdir(PRELOAD_DIR):
            preload_files = [
                os.path.join(PRELOAD_DIR, f)
                for f in os.listdir(PRELOAD_DIR)
                if f.endswith(".mp3")
            ]
            if preload_files:
                selected_file = random.choice(preload_files)
                try:
                    with open(selected_file, "rb") as f:
                        audio_data = f.read()
                    logger.info(f"[PRELOAD] ▶ Playing: {selected_file}")
                    user_input = os.path.basename(selected_file).replace(".mp3", "").replace("_", " ")
                except Exception as e:
                    logger.warning(f"[PRELOAD] ⚠ Error reading preload: {e}")

        if not audio_data or len(audio_data) < 1000:
            logger.warning(f"[PRELOAD] ⚠ Invalid preload – fallback for {persona}")
            audio_data = load_fallback(persona)
            used_fallback = True
            user_input = "[fallback used]"

        if not audio_data:
            await ws.send_text("HOLD — No preload or fallback audio available")
            await ws.close()
            return

        await ws.send_bytes(audio_data)
        log_turn(
            session_id=BOT_NAME,
            input_text=user_input,
            persona=persona,
            fallback_used=used_fallback,
            audio_bytes=audio_data,
            bot=BOT_NAME,
        )
        await ws.close()

    except WebSocketDisconnect:
        logger.warning("[WS] Disconnected during preload")
    except Exception as e:
        logger.error(f"[WS] Exception during preload: {e}")
        await ws.send_text(f"HOLD — Internal error: {str(e)}")
        await ws.close()
