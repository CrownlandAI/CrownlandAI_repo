# backend/api/thevoice/preload_http.py
from fastapi import APIRouter, HTTPException, Response
from pathlib import Path
import random
import logging

from backend.core.persona import get_active_persona
from backend.core.fallback import load_fallback
from backend.core.memory import log_turn

router = APIRouter()  # kein Prefix; Mounting erfolgt über den übergeordneten Router

BOT_NAME = "thevoice"
# Projektwurzel aus der Dateiposition ableiten: .../backend/api/thevoice/ → .../
ROOT_DIR = Path(__file__).resolve().parents[3]
PRELOAD_DIR = ROOT_DIR / "data" / "preloads" / BOT_NAME

logger = logging.getLogger("crownland.preload")

def _load_preload_or_fallback():
    """
    Lädt eine zufällige Preload-MP3 aus data/preloads/thevoice oder fällt
    auf die Persona-spezifische Fallback-Stimme zurück.
    Returns:
        (audio_bytes: bytes, used_fallback: bool, user_input: str, persona: str)
    """
    active = get_active_persona("__process__")
    persona = getattr(active, "name", "neutral")

    audio_data = None
    used_fallback = False
    user_input = None

    try:
        if PRELOAD_DIR.is_dir():
            mp3s = [p for p in PRELOAD_DIR.iterdir() if p.suffix.lower() == ".mp3"]
            logger.info(f"[PRELOAD] dir={PRELOAD_DIR} mp3_count={len(mp3s)}")
            if mp3s:
                sel = random.choice(mp3s)
                audio_data = sel.read_bytes()
                logger.info(f"[PRELOAD] ▶ Playing: {sel.name}")
                user_input = sel.stem.replace("_", " ")
        else:
            logger.warning(f"[PRELOAD] directory not found: {PRELOAD_DIR}")
    except Exception as e:
        logger.warning(f"[PRELOAD] ⚠ Error reading preload: {e}")

    if not audio_data or len(audio_data) < 1000:
        logger.warning(f"[PRELOAD] ⚠ Invalid/missing preload – fallback for {persona}")
        audio_data = load_fallback(persona)
        used_fallback = True
        user_input = "[fallback used]"

    return audio_data, used_fallback, user_input, persona

@router.get("/preload")
async def http_preload():
    audio_data, used_fallback, user_input, persona = _load_preload_or_fallback()
    if not audio_data:
        # enthält jetzt eine aussagekräftige Fehlermeldung
        raise HTTPException(status_code=404, detail=f"no preload or fallback available in {PRELOAD_DIR}")

    # Logging der Auslieferung
    log_turn(
        session_id=BOT_NAME,
        input_text=user_input,
        persona=persona,
        fallback_used=used_fallback,
        audio_bytes=audio_data,
        bot=BOT_NAME,
    )

    # MP3 direkt liefern
    return Response(content=audio_data, media_type="audio/mpeg")
