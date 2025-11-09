"""
Persona package exposing session management and voice-resolution helpers.
"""
from .manager import (  # noqa: F401
    PersonaManager,
    PersonaInfo,
    get_active,
    get_active_persona,
    persona_manager,
    resolve_voice_id,
    set_active_persona,
)
from .models import PERSONA_IO_MODE, PersonaMode  # noqa: F401
from .voice_map import resolve_voice_id as resolve_persona_voice_id  # noqa: F401

__all__ = [
    "PersonaManager",
    "PersonaInfo",
    "PersonaMode",
    "PERSONA_IO_MODE",
    "get_active",
    "get_active_persona",
    "persona_manager",
    "resolve_persona_voice_id",
    "resolve_voice_id",
    "set_active_persona",
]
