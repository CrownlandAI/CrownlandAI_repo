"""
Session-aware persona management utilities.
"""
from __future__ import annotations

from typing import Optional

from backend.core.persona import registry, session
from backend.core.persona.models import PERSONA_IO_MODE, PersonaInfo
from backend.core.persona.voice_map import resolve_voice_id
from backend.core.paths import THEVOICE


def set_active_persona(session_id: str, persona: str) -> PersonaInfo:
    """
    Store the persona for the session and return the canonical :class:`PersonaInfo`.
    Mirrors the legacy ``set_active_persona(session_id, persona)`` semantics.
    """
    return set_active_persona_for_bot(session_id, persona, bot=THEVOICE.name)


def set_active_persona_for_bot(session_id: str, persona: str, *, bot: Optional[str] = None) -> PersonaInfo:
    """
    Store the persona for the session within the given bot namespace.
    """
    slug = str(persona).strip().lower() or "sun"
    bot_name = (bot or THEVOICE.name or "thevoice").strip().lower()
    base_mode = registry.resolve_output_mode(bot_name, slug, fallback=PERSONA_IO_MODE.get(slug, "voice"))
    overrides = session.session_override_get(session_id)

    if overrides.get("text_only"):
        mode = "text" if slug == "sun" else "text_only"
        voice_id = None
    else:
        mode = base_mode
        voice_id = resolve_voice_id(slug, bot=bot_name)

    info = PersonaInfo(name=slug, voice_id=voice_id, io_mode=mode, bot=bot_name)
    session.sessions_set(session_id, info)
    return info


def get_active_persona(session_id: str, default: str = "sun") -> PersonaInfo:
    """
    Return the persona for ``session_id`` and update the cache to keep it normalised.
    """
    return get_active_persona_for_bot(session_id, default=default, bot=THEVOICE.name)


def get_active_persona_for_bot(session_id: str, default: str = "sun", *, bot: Optional[str] = None) -> PersonaInfo:
    """
    Return the persona for ``session_id`` and update the cache to keep it normalised.
    """
    target_bot = (bot or THEVOICE.name or "thevoice").strip().lower()
    cached = session.sessions_get(session_id)
    if cached is None or getattr(cached, "bot", target_bot) != target_bot:
        persona_name = registry.get_default_persona(target_bot, fallback=default)
        voice_id = resolve_voice_id(persona_name, bot=target_bot)
        mode = registry.resolve_output_mode(target_bot, persona_name, fallback=PERSONA_IO_MODE.get(persona_name, "voice"))
    else:
        persona_name = getattr(cached, "name", default)
        voice_id = getattr(cached, "voice_id", None)
        mode = getattr(cached, "io_mode", PERSONA_IO_MODE.get(persona_name, "voice"))

    overrides = session.session_override_get(session_id)
    if overrides.get("text_only"):
        mode = "text" if persona_name == "sun" else "text_only"
        voice_id = None
    elif not voice_id and mode != "text":
        voice_id = resolve_voice_id(persona_name, bot=target_bot)

    info = PersonaInfo(name=persona_name, voice_id=voice_id, io_mode=mode, bot=target_bot)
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
        bot: Optional[str] = None,
    ) -> PersonaInfo:
        _ = lang, voice_id  # kept for signature compatibility
        return set_active_persona_for_bot(session_id, persona, bot=bot)

    def current(self, session_id: str, *, bot: Optional[str] = None) -> PersonaInfo:
        return get_active_persona_for_bot(session_id, bot=bot)


persona_manager = PersonaManager()


__all__ = [
    "PersonaManager",
    "PersonaInfo",
    "get_active",
    "get_active_persona",
    "get_active_persona_for_bot",
    "persona_manager",
    "resolve_voice_id",
    "set_active_persona",
    "set_active_persona_for_bot",
]
