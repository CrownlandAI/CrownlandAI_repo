"""
Persona profile registry loaded from the SSOT prompt files.

The registry reads persona metadata from each bot's ``persona_profile`` path
as declared in ``env/system_map.yaml``. It exposes lightweight accessors so
the runtime can resolve default personas, output modes, and research notices
without hard-coding persona names.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Dict, Iterable, Optional

import yaml

from backend.core.paths import get_bot_paths


@dataclass(frozen=True)
class PersonaMeta:
    """Minimal persona metadata parsed from the profile YAML."""

    slug: str
    name: str
    output_mode: str
    allow_web_search: bool = False
    research_notice: Optional[str] = None
    research_status_label: Optional[str] = None


def _parse_persona_node(slug: str, node: dict) -> PersonaMeta:
    return PersonaMeta(
        slug=str(slug),
        name=node.get("name") or str(slug),
        output_mode=str(node.get("output_mode") or node.get("io_mode") or "voice"),
        allow_web_search=bool(node.get("allow_web_search")),
        research_notice=node.get("research_notice") or node.get("web_research_notice"),
        research_status_label=node.get("research_status_label")
        or node.get("web_research_status_label")
        or node.get("research_label"),
    )


@lru_cache(maxsize=16)
def _load_persona_profile(bot: str) -> Dict[str, PersonaMeta]:
    try:
        profile_path: Path = get_bot_paths(bot).persona_profile
    except Exception:
        return {}
    if not profile_path.is_file():
        return {}
    try:
        data = yaml.safe_load(profile_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return {}
    personas_node = data.get("personas") or {}
    if not isinstance(personas_node, dict):
        return {}

    personas: Dict[str, PersonaMeta] = {}
    for slug, node in personas_node.items():
        if not isinstance(node, dict):
            continue
        meta = _parse_persona_node(str(slug), node)
        personas[meta.slug] = meta
    return personas


def list_personas(bot: str) -> Dict[str, PersonaMeta]:
    """Return persona metadata for the given bot (cached)."""
    return dict(_load_persona_profile(bot))


def iter_personas(bot: str) -> Iterable[PersonaMeta]:
    """Yield persona metadata objects for the bot."""
    yield from _load_persona_profile(bot).values()


def get_persona(bot: str, slug: str) -> Optional[PersonaMeta]:
    """Return the metadata for a specific persona or ``None`` if absent."""
    return _load_persona_profile(bot).get(str(slug))


def get_default_persona(bot: str, fallback: str = "sun") -> str:
    """Pick the first configured persona or return the provided fallback."""
    personas = _load_persona_profile(bot)
    if personas:
        # Deterministic order by slug to avoid random defaults
        return sorted(personas.keys())[0]
    return fallback


def resolve_output_mode(bot: str, persona: str, *, fallback: str = "voice") -> str:
    """Resolve the output/io mode for the persona or return the fallback."""
    meta = get_persona(bot, persona)
    if meta:
        return meta.output_mode or fallback
    return fallback
