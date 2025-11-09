from __future__ import annotations

import os
import time
import json
import logging
from typing import AsyncIterator, Dict, Optional

import httpx

log = logging.getLogger("crownland.tts.elevenlabs")

BASE = "https://api.elevenlabs.io"

ENV_API_KEY   = os.getenv("ELEVENLABS_API_KEY", "")
MODEL_ID      = os.getenv("ELEVENLABS_MODEL_ID", "eleven_turbo_v2_5")
OUTPUT_FORMAT = os.getenv("ELEVENLABS_OUTPUT_FORMAT", "mp3_44100_128")
OPT_LAT       = int(os.getenv("ELEVENLABS_OPTIMIZE_LATENCY", "3"))
USE_STREAM    = os.getenv("ELEVENLABS_STREAM", "1") not in ("0", "false", "False", "")
VOICE_ID_DEF  = os.getenv("ELEVENLABS_VOICE_ID", "") or None
VOICE_NAME_DEF= os.getenv("ELEVENLABS_VOICE_NAME", "") or None

VOICE_SETTINGS_DEFAULT = {
    "stability": 0.45,
    "similarity_boost": 0.8,
    "style": 0.2,
    "use_speaker_boost": True
}

class ElevenLabsTTS:
    def __init__(self,
                 api_key: str = ENV_API_KEY,
                 model_id: str = MODEL_ID,
                 output_format: str = OUTPUT_FORMAT,
                 optimize_latency: int = OPT_LAT,
                 use_stream: bool = USE_STREAM,
                 default_voice_id: Optional[str] = VOICE_ID_DEF,
                 default_voice_name: Optional[str] = VOICE_NAME_DEF,
                 default_voice_settings: Optional[Dict] = None) -> None:
        if not api_key:
            raise RuntimeError("ELEVENLABS_API_KEY is not set")
        self.api_key = api_key
        self.model_id = model_id
        self.output_format = output_format
        self.optimize_latency = optimize_latency
        self.use_stream = use_stream
        self.default_voice_id = default_voice_id
        self.default_voice_name = default_voice_name
        self.default_voice_settings = default_voice_settings or VOICE_SETTINGS_DEFAULT

        self._voices_cache: Optional[Dict[str, str]] = None  # name->id
        self._voices_cache_at = 0.0

    def _headers(self, accept: str) -> Dict[str, str]:
        return {
            "xi-api-key": self.api_key,
            "accept": accept,
            "content-type": "application/json",
        }

    async def _refresh_voices(self) -> None:
        # Cache 5 Minuten
        if self._voices_cache and (time.time() - self._voices_cache_at) < 300:
            return
        async with httpx.AsyncClient(timeout=20) as client:
            r = await client.get(f"{BASE}/v1/voices", headers={"xi-api-key": self.api_key})
            try:
                r.raise_for_status()
            except httpx.HTTPStatusError:
                log.error("ElevenLabs voices list failed: %s %s", r.status_code, r.text)
                raise
            data = r.json()
            voices = {v.get("name","").lower(): v.get("voice_id","") for v in data.get("voices", [])}
            self._voices_cache = voices
            self._voices_cache_at = time.time()
            log.debug("Voices cached: %d", len(voices))

    async def resolve_voice_id(self, voice_id: Optional[str], voice_name: Optional[str]) -> str:
        if voice_id:
            return voice_id
        name = (voice_name or self.default_voice_name)
        if not name and self.default_voice_id:
            return self.default_voice_id
        if not name:
            raise RuntimeError("No voice specified: set ELEVENLABS_VOICE_ID or ELEVENLABS_VOICE_NAME")
        await self._refresh_voices()
        vid = (self._voices_cache or {}).get(name.lower())
        if not vid:
            raise RuntimeError(f"Voice '{name}' not found in your ElevenLabs account")
        return vid

    async def stream_tts(self,
                         text: str,
                         voice_id: Optional[str] = None,
                         voice_name: Optional[str] = None,
                         voice_settings: Optional[Dict] = None) -> AsyncIterator[bytes]:
        """
        Liefert Bytes‑Chunks (MP3) asynchron. Nutzt standardmäßig den Streaming‑Endpunkt.
        """
        vid = await self.resolve_voice_id(voice_id, voice_name)
        vs = voice_settings or self.default_voice_settings

        if self.use_stream:
            url = f"{BASE}/v1/text-to-speech/{vid}/stream"
            accept = "application/octet-stream"
            payload = {
                "text": text,
                "model_id": self.model_id,
                "voice_settings": vs,
                "optimize_streaming_latency": self.optimize_latency,
                "output_format": self.output_format
            }
        else:
            url = f"{BASE}/v1/text-to-speech/{vid}"
            accept = "audio/mpeg"
            payload = {
                "text": text,
                "model_id": self.model_id,
                "voice_settings": vs
            }

        log.debug("TTS POST %s (stream=%s)", url, self.use_stream)

        timeout = httpx.Timeout(connect=20, read=120)
        async with httpx.AsyncClient(timeout=timeout) as client:
            async with client.stream("POST", url, headers=self._headers(accept), json=payload) as resp:
                if resp.status_code >= 400:
                    raw = await resp.aread()  # Body lesen (wichtig fürs Debuggen)
                    msg = raw.decode("utf-8", "ignore")
                    log.error("ElevenLabs TTS HTTP %s: %s", resp.status_code, msg)
                    raise RuntimeError(f"ElevenLabs TTS failed: {resp.status_code} {msg}")

                async for chunk in resp.aiter_bytes():
                    if chunk:
                        yield chunk

    async def tts_bytes(self, text: str, **kw) -> bytes:
        out = bytearray()
        async for c in self.stream_tts(text, **kw):
            out.extend(c)
        return bytes(out)

