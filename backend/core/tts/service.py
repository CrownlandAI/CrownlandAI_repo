# backend/core/tts.py
# ElevenLabs TTS – Streaming (HTTP chunked) + Non-Streaming Fallback
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import threading
from typing import AsyncGenerator, AsyncIterator, Dict, Iterable, Optional
from urllib.parse import urlencode, urlparse

import httpx
import websockets
from websockets.exceptions import ConnectionClosed, ConnectionClosedError

from backend.core.env import get_env

log = logging.getLogger("crownland.tts")

# ─────────────────────────────────────────────────────────────────────────────
# Konfiguration (per ENV)
# ─────────────────────────────────────────────────────────────────────────────
ELEVEN_API_BASE = os.getenv("ELEVENLABS_API_BASE", "https://api.elevenlabs.io")
ELEVEN_API_KEY = (get_env("ELEVENLABS_API_KEY") or "").strip()

# Modell & Ausgabeformat (Server-seitig konfigurierbar)
ELEVEN_MODEL         = os.getenv("ELEVEN_MODEL", os.getenv("ELEVEN_MODEL_ID", "eleven_turbo_v2"))
# Prefer WebM/Opus for realtime streaming; fallback to mp3 via env override.
ELEVEN_OUTPUT_FORMAT = os.getenv("ELEVEN_OUTPUT_FORMAT", "webm_opus_44100")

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

# Application-level keepalive for ElevenLabs realtime WebSocket (seconds).
# The service closes with 1008 if no new text is received for a while.
# Keep this comfortably below the provider-side inactivity timeout.
ELEVEN_KEEPALIVE_SECS = float(os.getenv("ELEVEN_KEEPALIVE_SECS", "8.0"))

def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default


def _env_float(name: str, default: float) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    return value if value > 0 else default

STREAM_MAX_CHARS = max(16, _env_int("ELEVEN_STREAM_CHUNK_CHARS", _env_int("TTS_TEXT_CHUNK_CHARS", 60)))
STREAM_MIN_CHARS = max(8, min(STREAM_MAX_CHARS - 4, _env_int("ELEVEN_STREAM_MIN_CHARS", 16)))
STREAM_FORCE_FIRST_CHARS = max(4, min(STREAM_MAX_CHARS, _env_int("ELEVEN_STREAM_FORCE_FIRST_CHARS", 6)))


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
        from backend.core.persona import resolve_voice_id as _resolve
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


_MIN_CHUNK_MS = 50


# ─────────────────────────────────────────────────────────────────────────────
# ElevenLabs Realtime WebSocket Streaming
# ─────────────────────────────────────────────────────────────────────────────
def _normalize_chunk_schedule(values: Iterable[int], *, origin: str = "config") -> tuple[int, ...]:
    original = tuple(values)
    if not original:
        adjusted = (_MIN_CHUNK_MS,)
        log.warning("ElevenLabs chunk schedule from %s yielded no values; using %s ms floor", origin, adjusted)
        return adjusted

    adjusted: list[int] = []
    clamped = False
    for item in original:
        candidate = item if item >= _MIN_CHUNK_MS else _MIN_CHUNK_MS
        if candidate != item:
            clamped = True
        adjusted.append(candidate)

    result = tuple(adjusted)
    if clamped:
        log.warning(
            "Adjusted ElevenLabs chunk schedule (%s) to respect %s ms minimum: %s → %s",
            origin,
            _MIN_CHUNK_MS,
            original,
            result,
        )
    return result


def _load_chunk_schedule(default: tuple[int, ...]) -> tuple[int, ...]:
    raw = os.getenv("ELEVEN_CHUNK_SCHEDULE")
    if not raw:
        return _normalize_chunk_schedule(default, origin="default")
    try:
        values = [int(x.strip()) for x in raw.split(",") if x.strip()]
        result = tuple(v for v in values if v > 0)
        if result:
            return _normalize_chunk_schedule(result, origin="ELEVEN_CHUNK_SCHEDULE")
    except ValueError:
        log.warning("Invalid ELEVEN_CHUNK_SCHEDULE=%r (expected comma-separated ints)", raw)
    return _normalize_chunk_schedule(default, origin="default")


_DEFAULT_CHUNK_SCHEDULE: tuple[int, ...] = _load_chunk_schedule((80, 160, 240, 320))


def _build_ws_url(voice_id: str) -> str:
    base = ELEVEN_API_BASE.rstrip("/")
    parsed = urlparse(base if "://" in base else f"https://{base}")
    scheme = "wss" if parsed.scheme == "https" else "ws"
    netloc = parsed.netloc or parsed.path
    prefix = parsed.path.rstrip("/")
    path = f"{prefix}/v1/text-to-speech/{voice_id}/stream-input"
    query = urlencode(
        {
            "model_id": ELEVEN_MODEL,
            "output_format": ELEVEN_OUTPUT_FORMAT,
        }
    )
    return f"{scheme}://{netloc}{path}?{query}"


async def _async_text_chunker(source: AsyncIterator[str]) -> AsyncIterator[str]:
    """Aggregate streamed text into speech-friendly chunks.

    ElevenLabs expects chunks with word boundaries; we buffer until we hit a
    separator or a configurable size threshold, then emit with a trailing space.
    """
    hard_delimiters = (".", "!", "?", ":", ";", "\n")
    buffer = ""
    emitted_once = False
    async for fragment in source:
        if not fragment:
            continue
        buffer += fragment
        while buffer:
            flush_index: Optional[int] = None

            if len(buffer) >= STREAM_MAX_CHARS:
                flush_index = buffer.rfind(" ", 0, STREAM_MAX_CHARS)
                if flush_index == -1 or flush_index < STREAM_MIN_CHARS:
                    flush_index = STREAM_MAX_CHARS
            else:
                last_hard = -1
                for delimiter in hard_delimiters:
                    pos = buffer.rfind(delimiter)
                    if pos > last_hard:
                        last_hard = pos
                if last_hard != -1 and len(buffer) - last_hard >= 1:
                    flush_index = last_hard + 1
                elif len(buffer) >= STREAM_MIN_CHARS:
                    last_space = buffer.rfind(" ")
                    if last_space != -1:
                        flush_index = last_space + 1

            if flush_index is None and not emitted_once and len(buffer) >= STREAM_FORCE_FIRST_CHARS:
                flush_index = len(buffer)
            if flush_index is None and not emitted_once:
                flush_index = len(buffer)

            if flush_index is None or flush_index <= 0:
                break

            chunk = buffer[:flush_index]
            buffer = buffer[flush_index:]
            trimmed = chunk.strip()
            if not trimmed:
                continue
            emitted_once = True
            yield trimmed if trimmed.endswith(" ") else f"{trimmed} "
    if buffer:
        trimmed = buffer.strip()
        if trimmed:
            yield trimmed if trimmed.endswith(" ") else f"{trimmed} "


async def realtime_tts_stream_for_persona(
    text_stream: AsyncIterator[str],
    persona: Optional[str],
    *,
    chunk_length_schedule: Iterable[int] | None = None,
) -> AsyncGenerator[bytes, None]:
    """Bridge an async stream of text fragments into ElevenLabs realtime audio."""
    if not ELEVEN_API_KEY:
        log.error("ELEVENLABS_API_KEY is missing")
        return

    voice_id = _voice_id_for_persona(persona)
    if not voice_id:
        log.error("No ElevenLabs voice configured for persona=%r (ELEVEN_VOICE_* or ELEVEN_VOICE)", persona)
        return

    url = _build_ws_url(voice_id)
    headers = {
        "xi-api-key": ELEVEN_API_KEY,
        "accept": "application/json",
    }

    schedule = (
        _normalize_chunk_schedule(tuple(int(x) for x in chunk_length_schedule), origin="function")
        if chunk_length_schedule
        else _DEFAULT_CHUNK_SCHEDULE
    )
    voice_settings = _voice_settings_for_persona(persona)

    async def sender(ws):
        try:
            # Warm-up to trigger generator immediately
            warmup = {
                "text": " ",
                "try_trigger_generation": True,
                "voice_settings": voice_settings,
                "generation_config": {"chunk_length_schedule": list(schedule)},
            }
            await ws.send(json.dumps(warmup))

            # Producer: turn incoming fragments into speech-friendly chunks and feed a queue.
            queue: asyncio.Queue[Optional[str]] = asyncio.Queue(maxsize=32)

            async def produce_chunks() -> None:
                try:
                    async for chunk in _async_text_chunker(text_stream):
                        # Backpressure-aware put; drop empty chunks defensively
                        if chunk:
                            await queue.put(chunk)
                finally:
                    # Signal completion
                    await queue.put(None)

            producer_task = asyncio.create_task(produce_chunks())

            # Application-level keepalive loop: if no real text within interval, send a space
            keepalive = max(3.0, _env_float("ELEVEN_KEEPALIVE_SECS", ELEVEN_KEEPALIVE_SECS))
            last_send = asyncio.get_running_loop().time()

            try:
                while True:
                    timeout = max(0.1, keepalive - (asyncio.get_running_loop().time() - last_send))
                    try:
                        item = await asyncio.wait_for(queue.get(), timeout=timeout)
                    except asyncio.TimeoutError:
                        # Send application-level keepalive to prevent provider inactivity close
                        await ws.send(json.dumps({"text": " ", "try_trigger_generation": False}))
                        last_send = asyncio.get_running_loop().time()
                        continue

                    if item is None:
                        break

                    payload = {"text": item, "try_trigger_generation": True}
                    await ws.send(json.dumps(payload))
                    last_send = asyncio.get_running_loop().time()
            finally:
                if not producer_task.done():
                    producer_task.cancel()
                    try:
                        await producer_task
                    except asyncio.CancelledError:
                        pass
        except ConnectionClosedError as exc:
            log.warning("Realtime TTS sender connection closed: %s", exc)
        except Exception:
            log.exception("Realtime TTS sender failed")
            raise
        finally:
            try:
                await ws.send(json.dumps({"text": ""}))
            except Exception:
                # Socket might already be closed; that's fine.
                pass

    try:
        async with websockets.connect(
            url,
            extra_headers=headers,
            ping_interval=20,
            ping_timeout=20,
            max_size=None,
        ) as ws:
            sender_task = asyncio.create_task(sender(ws))
            try:
                async for raw in ws:
                    try:
                        data = json.loads(raw)
                    except json.JSONDecodeError:
                        continue
                    audio = data.get("audio")
                    if audio:
                        try:
                            yield base64.b64decode(audio)
                        except Exception:
                            log.warning("Failed to decode ElevenLabs realtime chunk (len=%s)", len(audio))
                    if data.get("isFinal") or data.get("event") == "completion":
                        break
            except ConnectionClosed as exc:
                if exc.code not in (1000, 1001):
                    log.warning("Realtime TTS connection closed unexpectedly: %s", exc)
            finally:
                if not sender_task.done():
                    sender_task.cancel()
                    try:
                        await sender_task
                    except asyncio.CancelledError:
                        pass
    except Exception as exc:
        log.exception("realtime_tts_stream_for_persona failed")
        raise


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


def generate_tts_audio(text: str, persona: Optional[str]) -> Optional[bytes]:
    """Backward-compatible alias retained for legacy imports/tests."""
    return generate_tts_audio_for_persona(text, persona)


async def async_generate_tts_audio_for_persona(text: str, persona: Optional[str]) -> Optional[bytes]:
    """Async wrapper to offload blocking ElevenLabs POST calls."""
    return await asyncio.to_thread(generate_tts_audio_for_persona, text, persona)
