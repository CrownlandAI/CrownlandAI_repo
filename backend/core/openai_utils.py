from __future__ import annotations

import os
from dataclasses import dataclass
from typing import Dict, Optional, Tuple

# GPT-4o (chat.completions) prefers cooler defaults; GPT-5 Responses stay locked at 1.0.
DEFAULT_CHAT_TEMPERATURE = 0.7
_RESPONSES_DEFAULT_TEMPERATURE = 1.0
_TEMPERATURE_LOCKED_PREFIXES: Tuple[str, ...] = ("gpt-5",)
_DEFAULT_WHISPER_MODEL = "gpt-4o-mini-transcribe"
_DEFAULT_WHISPER_CHUNK_SECONDS = 18
_DEFAULT_WHISPER_TIMEOUT_SECONDS = 45.0
_RESPONSES_MODEL_PREFIXES: Tuple[str, ...] = ("gpt-5",)
_REASONING_EFFORT_MODEL_PREFIXES: Tuple[str, ...] = ("gpt-5",)
_DEFAULT_REASONING_EFFORT = "medium"
_DEFAULT_RESPONSES_MAX_TOKENS = 4096
_DEFAULT_CHAT_COMPLETION_MAX_TOKENS = 800
_VALID_WEB_CONTEXT_SIZES = {"low", "medium", "high"}


@dataclass(frozen=True)
class WhisperSettings:
    """Centralised OpenAI Whisper configuration derived from environment variables."""

    model: str
    chunk_seconds: int
    timeout_seconds: float
    language: str | None


def resolve_chat_temperature(model: Optional[str], requested: Optional[float]) -> tuple[Optional[float], float]:
    """Return a pair (send_value, effective_value) for the given model/temperature."""
    try:
        norm_model = (model or "").strip().lower()
    except Exception:
        norm_model = ""
    locked = any(norm_model.startswith(prefix) for prefix in _TEMPERATURE_LOCKED_PREFIXES)
    default_temp = _RESPONSES_DEFAULT_TEMPERATURE if locked else DEFAULT_CHAT_TEMPERATURE

    if requested is None:
        return None, default_temp

    try:
        temp = float(requested)
    except (TypeError, ValueError):
        return None, default_temp

    if locked:
        return None, default_temp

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


def _normalise_whisper_language(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    value = raw.strip().lower()
    if not value or value in {"auto", "detect"}:
        return None
    return value


def get_whisper_settings() -> WhisperSettings:
    """Return the configured Whisper defaults or sensible fallbacks."""
    model = (os.getenv("OPENAI_WHISPER_MODEL") or _DEFAULT_WHISPER_MODEL).strip() or _DEFAULT_WHISPER_MODEL
    chunk_seconds = _env_int("WHISPER_CHUNK_SECONDS", _DEFAULT_WHISPER_CHUNK_SECONDS, minimum=0)
    timeout_seconds = _env_float("WHISPER_TIMEOUT_S", _DEFAULT_WHISPER_TIMEOUT_SECONDS, minimum=5.0)
    # Default to English to avoid auto-detect hops; override via OPENAI_WHISPER_LANGUAGE or set to "auto" to re-enable detection.
    language = _normalise_whisper_language(os.getenv("OPENAI_WHISPER_LANGUAGE", "en"))
    return WhisperSettings(model=model, chunk_seconds=chunk_seconds, timeout_seconds=timeout_seconds, language=language)


def openai_data_collection_headers() -> Dict[str, str]:
    """Header set that opts out of OpenAI data retention when supported."""
    raw = os.getenv("OPENAI_DATA_COLLECTION_OPT_OUT", "true")
    if str(raw).strip().lower() in {"0", "false", "no", "off"}:
        return {}
    return {"x-oa-data-collection-opt-out": "true"}


def _is_responses_model(model: Optional[str]) -> bool:
    try:
        norm = (model or "").strip().lower()
    except Exception:
        return False
    return any(norm.startswith(prefix) for prefix in _RESPONSES_MODEL_PREFIXES)


def should_use_responses_api(model: Optional[str]) -> bool:
    """
    Return True if the target model should use the Responses API.

    Honour OPENAI_USE_RESPONSES:
      - "0"/"false"/"off" → always use chat completions
      - "1"/"true"/"on"   → force Responses API
      - default "auto"    → infer from model prefix
    """
    override = os.getenv("OPENAI_USE_RESPONSES")
    if override:
        flag = override.strip().lower()
        if flag in {"0", "false", "no", "off"}:
            return False
        if flag in {"1", "true", "yes", "on"}:
            return True
    return _is_responses_model(model)


def supports_reasoning_effort(model: Optional[str]) -> bool:
    """Return True when the model supports the `reasoning.effort` request field."""
    try:
        norm = (model or "").strip().lower()
    except Exception:
        return False
    return any(norm.startswith(prefix) for prefix in _REASONING_EFFORT_MODEL_PREFIXES)


def get_reasoning_effort(default: str = _DEFAULT_REASONING_EFFORT) -> str:
    """
    Read OPENAI_REASONING_EFFORT from the environment and normalise it to
    OpenAI-supported values for the Responses API: `none`, `low`, `medium`, `high`.
    """
    raw = (os.getenv("OPENAI_REASONING_EFFORT") or default or "").strip().lower()
    mapping = {
        "none": "none",
        "minimal": "low",
        "minimum": "low",
        "min": "low",
        "low": "low",
        "lite": "low",
        "light": "low",
        "medium": "medium",
        "med": "medium",
        "standard": "medium",
        "high": "high",
        "heavy": "high",
        "max": "high",
        "intense": "high",
    }
    return mapping.get(raw, mapping.get(default, "low"))


def get_max_completion_tokens(model: Optional[str]) -> int:
    """
    Return the configured max output tokens for completion/response calls.
    Responses models (GPT-5) default to a higher ceiling, but the value can be
    overridden via OPENAI_MAX_COMPLETION_TOKENS.
    """
    env_value = _env_int("OPENAI_MAX_COMPLETION_TOKENS", 0, minimum=0)
    if env_value:
        return env_value
    if _is_responses_model(model):
        return _DEFAULT_RESPONSES_MAX_TOKENS
    return _DEFAULT_CHAT_COMPLETION_MAX_TOKENS


def completion_token_parameter(model: Optional[str]) -> str:
    """Return the correct request parameter name for output-token limits."""
    return "max_completion_tokens" if _is_responses_model(model) else "max_tokens"


def is_web_search_enabled() -> bool:
    """Return True when the web search integration toggle is enabled."""
    raw = os.getenv("ENABLE_OPENAI_WEB_SEARCH")
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def is_web_search_model_vote_enabled() -> bool:
    """Return True when the optional model-vote gate for web search is enabled."""
    raw = os.getenv("OPENAI_WEB_SEARCH_MODEL_VOTE")
    if raw is None:
        return False
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def get_web_search_model_vote_model(default: str = "gpt-4o-mini") -> str:
    """Resolve the lightweight model used for the optional web-search vote."""
    raw = (os.getenv("OPENAI_WEB_SEARCH_MODEL") or default or "").strip()
    return raw or default


def get_web_search_model_vote_timeout_ms(default: int = 1200) -> int:
    """Return the timeout (ms) for the optional model vote."""
    return _env_int("OPENAI_WEB_SEARCH_MODEL_TIMEOUT_MS", default, minimum=250)


def get_web_search_context_size() -> str:
    """
    Resolve the desired OpenAI web search context size.
    Defaults to `low` as per cost guidance for GPT-5 web search.
    """
    raw = (os.getenv("OPENAI_WEB_SEARCH_CONTEXT_SIZE") or "low").strip().lower()
    if raw not in _VALID_WEB_CONTEXT_SIZES:
        return "low"
    return raw


def get_web_search_location() -> dict[str, str]:
    """
    Parse OPENAI_WEB_SEARCH_LOCATION into a dict understood by OpenAI web search.
    Accepts comma-separated key=value pairs, e.g. "country=CA,region=BC,city=Vancouver".
    """
    raw = os.getenv("OPENAI_WEB_SEARCH_LOCATION")
    if not raw:
        return {}
    parts = [segment.strip() for segment in raw.split(",") if segment.strip()]
    out: dict[str, str] = {}
    for part in parts:
        if "=" not in part:
            continue
        key, value = part.split("=", 1)
        k = key.strip().lower()
        v = value.strip()
        if not k or not v:
            continue
        if k in {"country", "region", "city", "timezone", "type"}:
            out[k] = v
    if out and "type" not in out:
        out["type"] = "approximate"
    return out
