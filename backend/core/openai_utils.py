from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

DEFAULT_CHAT_TEMPERATURE = 1.0
_TEMPERATURE_LOCKED_PREFIXES: Tuple[str, ...] = ("gpt-5",)
_DEFAULT_WHISPER_MODEL = "gpt-4o-mini-transcribe"
_DEFAULT_WHISPER_CHUNK_SECONDS = 18
_DEFAULT_WHISPER_TIMEOUT_SECONDS = 45.0


@dataclass(frozen=True)
class WhisperSettings:
    """Centralised OpenAI Whisper configuration derived from environment variables."""

    model: str
    chunk_seconds: int
    timeout_seconds: float
    language: str | None


def resolve_chat_temperature(model: Optional[str], requested: Optional[float]) -> tuple[Optional[float], float]:
    """Return a pair (send_value, effective_value) for the given model/temperature."""
    if requested is None:
        return None, DEFAULT_CHAT_TEMPERATURE

    try:
        norm_model = (model or "").strip().lower()
    except Exception:
        norm_model = ""

    try:
        temp = float(requested)
    except (TypeError, ValueError):
        return None, DEFAULT_CHAT_TEMPERATURE

    if temp == DEFAULT_CHAT_TEMPERATURE:
        return temp, DEFAULT_CHAT_TEMPERATURE

    if any(norm_model.startswith(prefix) for prefix in _TEMPERATURE_LOCKED_PREFIXES):
        return None, DEFAULT_CHAT_TEMPERATURE

    return temp, temp


def _env_int(name: str, default: int, *, minimum: int = 0) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    if value < minimum:
        return default
    return value


def _env_float(name: str, default: float, *, minimum: float | None = None) -> float:
    raw = os.getenv(name)
    if raw is None:
        return default
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return default
    if minimum is not None and value < minimum:
        return default
    return value


def get_whisper_settings() -> WhisperSettings:
    """Return the configured Whisper defaults or sensible fallbacks."""
    model = (os.getenv("OPENAI_WHISPER_MODEL") or _DEFAULT_WHISPER_MODEL).strip() or _DEFAULT_WHISPER_MODEL
    chunk_seconds = _env_int("WHISPER_CHUNK_SECONDS", _DEFAULT_WHISPER_CHUNK_SECONDS, minimum=0)
    timeout_seconds = _env_float("WHISPER_TIMEOUT_S", _DEFAULT_WHISPER_TIMEOUT_SECONDS, minimum=5.0)
    language = (os.getenv("OPENAI_WHISPER_LANGUAGE") or "").strip().lower()
    if not language:
        language = "en"
    return WhisperSettings(model=model, chunk_seconds=chunk_seconds, timeout_seconds=timeout_seconds, language=language)


def openai_data_collection_headers() -> Dict[str, str]:
    """Header set that opts out of OpenAI data retention when supported."""
    raw = os.getenv("OPENAI_DATA_COLLECTION_OPT_OUT", "true")
    if str(raw).strip().lower() in {"0", "false", "no", "off"}:
        return {}
    return {"x-oa-data-collection-opt-out": "true"}
