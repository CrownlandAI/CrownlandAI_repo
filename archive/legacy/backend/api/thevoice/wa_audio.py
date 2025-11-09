from __future__ import annotations

import json
import logging
from typing import Optional

from starlette.websockets import WebSocket

from .tts_elevenlabs import ElevenLabsTTS

log = logging.getLogger("crownland.ws_audio")

TTS = ElevenLabsTTS()

# Persona -> Voice Mapping (optional)
PERSONA_TO_VOICE = {
    "young": {"voice_id": "21m00Tcm4TlvDq8ikWAM"},  # Rachel
    # "altman": {"voice_id": "cjVigY5qzO86Huf0OWal"},  # Eric (Beispiel)
}

async def send_audio_over_ws(ws: WebSocket, text: str, persona: Optional[str] = None) -> None:
    """
    Streamt ElevenLabs-MP3 an den Client mit Marker:
      {"type":"audio_stream_start","codec":"audio/mpeg"}
      ...binäre MP3-Frames...
      {"type":"audio_stream_end"}
    """
    voice_kw = PERSONA_TO_VOICE.get(persona or "", {})
    codec = "audio/mpeg"

    await ws.send_text(json.dumps({"type": "audio_stream_start", "codec": codec}))

    try:
        async for chunk in TTS.stream_tts(text, **voice_kw):
            await ws.send_bytes(chunk)
    except Exception as e:
        log.exception("TTS streaming failed: %s", e)
        # Optional: hier Offline-Fallback senden
        # with open("assets/young_offline.mp3","rb") as f:
        #     await ws.send_bytes(f.read())
    finally:
        await ws.send_text(json.dumps({"type": "audio_stream_end"}))

