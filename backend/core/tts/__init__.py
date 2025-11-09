"""
Text-to-speech service API for Crownland core.

This package exposes a stable surface while the implementation details
live in :mod:`backend.core.tts.service`.  Keeping the public imports here
ensures existing call sites (`from backend.core import tts`) continue to
work after the module → package refactor.
"""
from .service import (  # noqa: F401 re-exported for external consumers
    ELEVEN_API_BASE,
    ELEVEN_API_KEY,
    ELEVEN_MODEL,
    ELEVEN_OPT_LAT,
    ELEVEN_OUTPUT_FORMAT,
    ELEVEN_USE_SDK,
    STREAM_MAX_CHARS,
    STREAM_MIN_CHARS,
    astream_tts_for_persona,
    async_generate_tts_audio_for_persona,
    generate_tts_audio,
    generate_tts_audio_for_persona,
    realtime_tts_stream_for_persona,
)

__all__ = [
    "ELEVEN_API_BASE",
    "ELEVEN_API_KEY",
    "ELEVEN_MODEL",
    "ELEVEN_OPT_LAT",
    "ELEVEN_OUTPUT_FORMAT",
    "ELEVEN_USE_SDK",
    "STREAM_MAX_CHARS",
    "STREAM_MIN_CHARS",
    "astream_tts_for_persona",
    "async_generate_tts_audio_for_persona",
    "generate_tts_audio",
    "generate_tts_audio_for_persona",
    "realtime_tts_stream_for_persona",
]
