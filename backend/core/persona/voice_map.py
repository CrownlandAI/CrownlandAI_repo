"""
Voice-id resolution helpers backed by each bot's ``voice_map.yaml``.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Dict, List, Optional

import yaml

from backend.core.paths import get_bot_paths, list_bot_names

_CANONICAL_PERSONA: Dict[str, str] = {
    "sam altman": "altman",
    "altman": "altman",
    "sam": "altman",
    "anita anand": "anand",
    "anand": "anand",
    "nora young": "young",
    "young": "young",
    "nora": "young",
    "the vancouver sun": "sun",
    "vancouver sun": "sun",
    "sun": "sun",
    "polaris": "polaris",
    "world crisis analyst": "polaris",
}


def _canonicalise_persona(persona: str) -> str:
    key = (persona or "").strip().lower()
    return _CANONICAL_PERSONA.get(key, key)


@lru_cache(maxsize=16)
def _load_voice_map(bot: str) -> Dict:
    """
    Load and cache the voice map specification for a bot.

    The loader accepts both the modern SSOT structure::

        personas:
          altman:
            voice_id: "..."

    as well as flatter dictionaries where the persona slug is the top-level
    key.  Missing or malformed files result in an empty mapping.
    """
    try:
        path = get_bot_paths(bot).voice_map
    except Exception:
        return {}
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    return data if isinstance(data, dict) else {}


def resolve_voice_id(persona: str, *, bot: Optional[str] = None) -> Optional[str]:
    """
    Resolve the ElevenLabs voice id for the persona.

    ``bot`` can be specified to restrict the lookup to a particular bot.
    Without it, the resolver prefers the historical The Voice mapping and
    then iterates over all configured bots.
    """
    slug = _canonicalise_persona(persona)
    if slug == "sun":  # text only
        return None

    candidates: List[str] = []
    if bot:
        candidates.append(str(bot).strip().lower())
    else:
        candidates.append("thevoice")
        for name in list_bot_names():
            key = str(name).strip().lower()
            if key not in candidates:
                candidates.append(key)

    for candidate in candidates:
        spec = _load_voice_map(candidate) or {}
        node = None
        if isinstance(spec.get("personas"), dict):
            node = spec["personas"].get(slug)
        else:
            node = spec.get(slug)
        if isinstance(node, dict):
            voice_id = node.get("voice_id") or node.get("id") or node.get("voiceId")
            if voice_id:
                return str(voice_id)
        elif isinstance(node, str):
            cleaned = node.strip()
            if cleaned:
                return cleaned
    return None


__all__ = ["resolve_voice_id"]
