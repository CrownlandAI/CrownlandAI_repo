"""
Typed representations of persona metadata used throughout the backend.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Literal, Optional

PersonaMode = Literal["voice", "text", "text_only"]


@dataclass(frozen=True)
class PersonaInfo:
    """Canonical persona payload cached per session."""

    name: str
    voice_id: Optional[str]
    io_mode: PersonaMode
    bot: Optional[str] = None


# Default input/output configuration per persona slug.
PERSONA_IO_MODE = {
    "sun": "text",
    "altman": "voice",
    "anand": "voice",
    "young": "voice",
    "polaris": "voice",
}

__all__ = ["PersonaInfo", "PersonaMode", "PERSONA_IO_MODE"]
