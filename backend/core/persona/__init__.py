"""
Persona package exposing session management and voice-resolution helpers.
"""
from .manager import (  # noqa: F401
    PersonaManager,
    PersonaInfo,
    get_active,
    get_active_persona,
    get_active_persona_for_bot,
    persona_manager,
    resolve_voice_id,
    set_active_persona,
    set_active_persona_for_bot,
)
from .models import PERSONA_IO_MODE, PersonaMode  # noqa: F401
from .registry import PersonaMeta, get_default_persona, iter_personas, list_personas  # noqa: F401
from .voice_map import resolve_voice_id as resolve_persona_voice_id  # noqa: F401

__all__ = [
    "PersonaManager",
    "PersonaInfo",
    "PersonaMode",
    "PERSONA_IO_MODE",
    "get_active",
    "get_active_persona",
    "get_active_persona_for_bot",
    "persona_manager",
    "resolve_persona_voice_id",
    "resolve_voice_id",
    "set_active_persona",
    "set_active_persona_for_bot",
    "PersonaMeta",
    "list_personas",
    "iter_personas",
    "get_default_persona",
]
