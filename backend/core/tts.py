# backend/core/tts.py
# ElevenLabs TTS – Streaming (HTTP chunked) + Non-Streaming Fallback
from __future__ import annotations

import os
import json
import logging
from typing import AsyncGenerator, Optional, Dict
import asyncio
import threading

import httpx

log = logging.getLogger("crownland.tts")

# ─────────────────────────────────────────────────────────────────────────────
# Konfiguration (per ENV)
# ─────────────────────────────────────────────────────────────────────────────
ELEVEN_API_BASE = os.getenv("ELEVENLABS_API_BASE", "https://api.elevenlabs.io")
ELEVEN_API_KEY  = os.getenv("ELEVENLABS_API_KEY", "").strip()

# Modell & Ausgabeformat (Server-seitig konfigurierbar)
ELEVEN_MODEL         = os.getenv("ELEVEN_MODEL", os.getenv("ELEVEN_MODEL_ID", "eleven_turbo_v2"))
ELEVEN_OUTPUT_FORMAT = os.getenv("ELEVEN_OUTPUT_FORMAT", "mp3_44100_128")

# Streaming-Latenz (0..4 – je höher, desto geringere Latenz, ggf. Qualitätsabstriche)
ELEVEN_OPT_LAT = int(os.getenv("ELEVEN_OPTIMIZE_STREAMING_LATENCY",
                               os.getenv("ELEVEN_OPTIMIZE_LATENCY", "2")))

# Voice Settings Defaults (global) – persona-spezifisch überschreibbar
DEF_STABILITY        = float(os.getenv("ELEVEN_STABILITY", "0.40"))
DEF_SIMILARITY       = float(os.getenv("ELEVEN_SIMILARITY", "0.80"))
DEF_STYLE            = float(os.getenv("ELEVEN_STYLE", "0.00"))
DEF_SPEAKER_BOOST    = os.getenv("ELEVEN_SPEAKER_BOOST", "true").strip().lower() in {"1","true","yes","on"}

# Optional: prefer official SDK for streaming
ELEVEN_USE_SDK = os.getenv("ELEVEN_USE_SDK", "").strip().lower() in {"1","true","yes","on"}


# ─────────────────────────────────────────────────────────────────────────────
# Persona → Voice-ID (ENV-gestützt)
#   ELEVEN_VOICE_altman=0GoLoBHogFMTLhDROxLD
#   ELEVEN_VOICE=defaultVoiceId (Fallback)
# ─────────────────────────────────────────────────────────────────────────────
def _env_bool(val: str, default: bool) -> bool:
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def _voice_id_for_persona(persona: Optional[str]) -> Optional[str]:
    """
    Resolve Voice-ID, preferring YAML SSOT (voice_map.yaml via persona_manager),
    falling back to environment mapping.
    ENV fallback keys:
      persona-specific: ELEVEN_VOICE_<PERSONA>, ELEVEN_VOICE_ID_<PERSONA>,
                        ELEVENLABS_VOICE_<PERSONA>, ELEVENLABS_VOICE_ID_<PERSONA>
      defaults:         ELEVEN_VOICE, ELEVEN_VOICE_ID, ELEVENLABS_VOICE,
                        ELEVENLABS_VOICE_ID, ELEVEN_VOICE_DEFAULT
    """
    # Prefer YAML SSOT
    try:
        from backend.core.persona_manager import resolve_voice_id as _resolve
        if persona:
            vid = _resolve(str(persona))
            if vid:
                return vid
    except Exception:
        pass

    def _get(name: str) -> Optional[str]:
        val = os.getenv(name)
        return val.strip() if val and val.strip() else None

    if persona:
        up = persona.upper().replace("-", "_").replace(" ", "_")
        for key in (
            f"ELEVEN_VOICE_{up}",
            f"ELEVEN_VOICE_ID_{up}",
            f"ELEVENLABS_VOICE_{up}",
            f"ELEVENLABS_VOICE_ID_{up}",
        ):
            vid = _get(key)
            if vid:
                return vid

    for key in (
        "ELEVEN_VOICE",
        "ELEVEN_VOICE_ID",
        "ELEVENLABS_VOICE",
        "ELEVENLABS_VOICE_ID",
        "ELEVEN_VOICE_DEFAULT",
    ):
        vid = _get(key)
        if vid:
            return vid
    return None



def _voice_settings_for_persona(persona: Optional[str]) -> Dict:
    up = (persona or "").upper().replace("-", "_").replace(" ", "_")
    stability     = float(os.getenv(f"ELEVEN_STABILITY_{up}",     str(DEF_STABILITY)))
    similarity    = float(os.getenv(f"ELEVEN_SIMILARITY_{up}",    str(DEF_SIMILARITY)))
    style         = float(os.getenv(f"ELEVEN_STYLE_{up}",         str(DEF_STYLE)))
    speaker_boost = _env_bool(os.getenv(f"ELEVEN_SPEAKER_BOOST_{up}", str(DEF_SPEAKER_BOOST).lower()),
                              DEF_SPEAKER_BOOST)
    return {
        "stability": stability,
        "similarity_boost": similarity,
        "style": style,
        "use_speaker_boost": speaker_boost,
    }


# ─────────────────────────────────────────────────────────────────────────────
# Streaming‑API: liefert Bytes in Chunks (für WS-Weiterleitung)
# ─────────────────────────────────────────────────────────────────────────────
async def astream_tts_for_persona(text: str, persona: Optional[str]) -> AsyncGenerator[bytes, None]:
    """
    Liefert einen Async-Byte-Stream von ElevenLabs (HTTP chunked).
    WS-Caller schickt die Chunks unverändert an den Browser.
    """
    if not ELEVEN_API_KEY:
        log.error("ELEVENLABS_API_KEY is missing")
        return

    voice_id = _voice_id_for_persona(persona)
    if not voice_id:
        log.error("No ElevenLabs voice configured for persona=%r (ELEVEN_VOICE_* or ELEVEN_VOICE)", persona)
        return

    # Preferred: official SDK (if opted-in and installed). Fallback: raw httpx stream
    if ELEVEN_USE_SDK:
        try:
            from elevenlabs.client import ElevenLabs  # type: ignore
        except Exception:
            # Reduce noise: degrade to info; we already fall back seamlessly
            log.info("ELEVEN_USE_SDK=true but 'elevenlabs' package not installed; falling back to httpx")
        else:
            try:
                client = ElevenLabs(api_key=ELEVEN_API_KEY)
                stream_iter = client.text_to_speech.stream(
                    text=text,
                    voice_id=voice_id,
                    model_id=ELEVEN_MODEL,
                    # SDK infers output format from headers/models; explicit settings via kwargs may differ by version
                    # We keep server-side voice settings consistent:
                    voice_settings=_voice_settings_for_persona(persona),
                )

                loop = asyncio.get_running_loop()
                queue: asyncio.Queue = asyncio.Queue()

                def producer():
                    try:
                        for part in stream_iter:
                            if isinstance(part, (bytes, bytearray)) and part:
                                loop.call_soon_threadsafe(queue.put_nowait, bytes(part))
                    except Exception as e:
                        log.exception("elevenlabs SDK stream failed: %s", e)
                    finally:
                        loop.call_soon_threadsafe(queue.put_nowait, None)

                threading.Thread(target=producer, daemon=True).start()

                while True:
                    chunk = await queue.get()
                    if chunk is None:
                        break
                    yield chunk
                return
            except Exception as e:
                log.exception("astream via SDK failed, falling back: %s", e)

    # Fallback: direct HTTP chunked stream
    url = f"{ELEVEN_API_BASE}/v1/text-to-speech/{voice_id}/stream"
    headers = {
        "xi-api-key": ELEVEN_API_KEY,
        "accept": "application/octet-stream",
        "content-type": "application/json",
    }
    payload = {
        "text": text,
        "model_id": ELEVEN_MODEL,
        "voice_settings": _voice_settings_for_persona(persona),
        "output_format": ELEVEN_OUTPUT_FORMAT,
        "optimize_streaming_latency": ELEVEN_OPT_LAT,
    }

    timeout = httpx.Timeout(60.0, connect=15.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        try:
            async with client.stream("POST", url, headers=headers, json=payload) as resp:
                if resp.status_code != 200:
                    body = await resp.aread()
                    log.error(
                        "ElevenLabs STREAM %s (voice=%s, model=%s, fmt=%s, lat=%s) body=%r",
                        resp.status_code,
                        voice_id,
                        ELEVEN_MODEL,
                        ELEVEN_OUTPUT_FORMAT,
                        ELEVEN_OPT_LAT,
                        body[:600],
                    )
                    return
                async for chunk in resp.aiter_bytes():
                    if chunk:
                        yield chunk
        except Exception as e:
            log.exception("astream_tts_for_persona failed: %s", e)
            return


# ─────────────────────────────────────────────────────────────────────────────
# Non‑Streaming‑API: erzeugt komplette MP3‑Bytes (Fallback)
# ─────────────────────────────────────────────────────────────────────────────
def generate_tts_audio_for_persona(text: str, persona: Optional[str]) -> Optional[bytes]:
    """
    Klassischer Weg (einmaliger MP3‑Blob). Nur verwenden, wenn Streaming abgeschaltet ist.
    """
    if not ELEVEN_API_KEY:
        log.error("ELEVENLABS_API_KEY is missing")
        return None

    voice_id = _voice_id_for_persona(persona)
    if not voice_id:
        log.error("No ElevenLabs voice configured for persona=%r (ELEVEN_VOICE_* or ELEVEN_VOICE)", persona)
        return None

    url = f"{ELEVEN_API_BASE}/v1/text-to-speech/{voice_id}"
    headers = {
        "xi-api-key": ELEVEN_API_KEY,
        "accept": "audio/mpeg",
        "content-type": "application/json",
    }
    payload = {
        "text": text,
        "model_id": ELEVEN_MODEL,
        "voice_settings": _voice_settings_for_persona(persona),
        "output_format": ELEVEN_OUTPUT_FORMAT,
    }

    with httpx.Client(timeout=httpx.Timeout(60.0, connect=15.0)) as client:
        try:
            resp = client.post(url, headers=headers, json=payload)
        except Exception as e:
            log.exception("ElevenLabs TTS POST failed: %s", e)
            return None

        if resp.status_code != 200:
            body = resp.content[:600]
            req_id = resp.headers.get("x-request-id") or resp.headers.get("X-Request-Id")
            log.error("ElevenLabs TTS %s (voice=%s, model=%s, fmt=%s) req_id=%s body=%r",
                      resp.status_code, voice_id, ELEVEN_MODEL, ELEVEN_OUTPUT_FORMAT, req_id, body)
            return None

        return resp.content
