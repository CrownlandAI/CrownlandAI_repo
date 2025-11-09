"""
Session-aware persona management utilities.
"""
from __future__ import annotations

from typing import Optional

from backend.core.persona import session
from backend.core.persona.models import PERSONA_IO_MODE, PersonaInfo
from backend.core.persona.voice_map import resolve_voice_id


def set_active_persona(session_id: str, persona: str) -> PersonaInfo:
    """
    Store the persona for the session and return the canonical :class:`PersonaInfo`.
    Mirrors the legacy ``set_active_persona(session_id, persona)`` semantics.
    """
    slug = str(persona).strip().lower() or "sun"
    base_mode = PERSONA_IO_MODE.get(slug, "voice")
    overrides = session.session_override_get(session_id)

    if overrides.get("text_only"):
        mode = "text" if slug == "sun" else "text_only"
        voice_id = None
    else:
        mode = base_mode
        voice_id = resolve_voice_id(slug)

    info = PersonaInfo(name=slug, voice_id=voice_id, io_mode=mode)
    session.sessions_set(session_id, info)
    return info


def get_active_persona(session_id: str, default: str = "sun") -> PersonaInfo:
    """
    Return the persona for ``session_id`` and update the cache to keep it normalised.
    """
    cached = session.sessions_get(session_id)
    if cached is None:
        persona_name = default
        voice_id = resolve_voice_id(default)
        mode = PERSONA_IO_MODE.get(default, "voice")
    else:
        persona_name = getattr(cached, "name", default)
        voice_id = getattr(cached, "voice_id", None)
        mode = getattr(cached, "io_mode", PERSONA_IO_MODE.get(persona_name, "voice"))

    overrides = session.session_override_get(session_id)
    if overrides.get("text_only"):
        mode = "text" if persona_name == "sun" else "text_only"
        voice_id = None
    elif not voice_id and mode != "text":
        voice_id = resolve_voice_id(persona_name)

    info = PersonaInfo(name=persona_name, voice_id=voice_id, io_mode=mode)
    session.sessions_set(session_id, info)
    return info


def get_active() -> str:
    """Alias kept for legacy code that expected ``get_active()``."""
    return get_active_persona("__process__").name


class PersonaManager:
    """Session-bound persona controller mirroring the previous singleton."""

    def activate(
        self,
        session_id: str,
        persona: str,
        lang: str = "en",
        voice_id: Optional[str] = None,
    ) -> PersonaInfo:
        _ = lang, voice_id  # kept for signature compatibility
        return set_active_persona(session_id, persona)

    def current(self, session_id: str) -> PersonaInfo:
        return get_active_persona(session_id)


persona_manager = PersonaManager()


__all__ = [
    "PersonaManager",
    "PersonaInfo",
    "get_active",
    "get_active_persona",
    "persona_manager",
    "resolve_voice_id",
    "set_active_persona",
]
