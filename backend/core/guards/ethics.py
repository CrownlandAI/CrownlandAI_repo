# /home/ubuntu/CrownlandAI_new/backend/core/ethics.py
from __future__ import annotations
import logging
import re
from typing import Final

log = logging.getLogger("crownland.ethics")

# Entfernt Steuerzeichen außerhalb der sichtbaren Unicode-Bereiche
_ALLOWED_RE: Final = re.compile(r"[^\x09\x0A\x0D\x20-\x7E\u00A0-\uFFFF]")

def _sanitize(text: str, max_len: int) -> str:
    """Sanitize & hard-clip; gibt IMMER einen String zurück."""
    if not isinstance(text, str):
        text = str(text or "")
    cleaned = _ALLOWED_RE.sub("", text)
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    cleaned = re.sub(r"\s*\n\s*", "\n", cleaned)
    cleaned = cleaned.strip()
    if len(cleaned) > max_len:
        log.warning("[Guard] text clipped from %d to %d chars", len(cleaned), max_len)
        cleaned = cleaned[:max_len]
    return cleaned

def embedding_guard(user_input: str) -> str:
    """Eingangssicherung: niemals blockieren, nur sanitisieren & kürzen."""
    text = _sanitize(user_input, max_len=1000)
    if not text:
        log.info("[Guard] empty after sanitize")
        return ""
    log.debug("[Guard] pass (%d chars)", len(text))
    return text

def guard_output(answer: str) -> str:
    """Ausgangssicherung für Modellantworten – sanitisieren & kürzen, kein Block."""
    safe = _sanitize(answer, max_len=2000)
    return safe
