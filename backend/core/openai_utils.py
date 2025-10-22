from __future__ import annotations

from typing import Optional, Tuple

DEFAULT_CHAT_TEMPERATURE = 1.0
_TEMPERATURE_LOCKED_PREFIXES: Tuple[str, ...] = ("gpt-5",)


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
