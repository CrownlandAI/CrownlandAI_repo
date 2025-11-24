from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List

import yaml
from fastapi import APIRouter

from backend.core.bots import blueprint as bp_utils
from backend.core.paths import ROOT, SYSTEM_MAP

router = APIRouter()


def _load_system_map() -> Dict[str, Any]:
    try:
        return yaml.safe_load(Path(SYSTEM_MAP).read_text(encoding="utf-8")) or {}
    except Exception:
        return {}


def _load_personas(profile_path: Path | None) -> List[Dict[str, Any]]:
    personas: list[dict[str, Any]] = []
    if not profile_path or not profile_path.is_file():
        return personas
    try:
        data = yaml.safe_load(profile_path.read_text(encoding="utf-8")) or {}
    except Exception:
        return personas
    if not isinstance(data, dict):
        return personas
    persona_map = data.get("personas") or {}
    if not isinstance(persona_map, dict):
        return personas
    for slug, node in persona_map.items():
        if not isinstance(node, dict):
            continue
        personas.append(
            {
                "slug": str(slug),
                "name": node.get("name") or str(slug),
                "output_mode": node.get("output_mode") or node.get("io_mode") or "voice",
                "allow_web_search": bool(node.get("allow_web_search")),
                "research_notice": node.get("research_notice") or node.get("web_research_notice"),
                "research_status_label": node.get("research_status_label")
                or node.get("web_research_status_label")
                or node.get("research_label"),
            }
        )
    return personas


def load_bots_meta(*, filter_ready: bool = False) -> List[Dict[str, Any]]:
    system_map = _load_system_map()
    bots_cfg = system_map.get("bots") or {}
    bots: list[dict[str, Any]] = []

    for slug, cfg in bots_cfg.items():
        try:
            bp = bp_utils.blueprint_from_mapping(
                slug,
                cfg or {},
                root=ROOT,
                require_ready=False,
                check_files=False,
            )
            status = bp.status or "draft"
            persona_profile_path = bp.config.persona_profile
        except Exception:
            bp = None
            status = "invalid"
            persona_profile_path = None

        if filter_ready and status != "ready":
            continue
        ws_prefix = (cfg or {}).get("ws_prefix") or f"/api/{slug}/ws/"
        unit = (cfg or {}).get("unit") or f"crownland@{slug}.service"
        personas = _load_personas(persona_profile_path)
        bots.append(
            {
                "slug": slug,
                "ws_prefix": ws_prefix,
                "unit": unit,
                "status": status,
                "personas": personas,
                "prompts_dir": str(getattr(getattr(bp, "config", None), "prompts_dir", "")),
            }
        )
    return bots


@router.get("/bots/meta")
def bots_meta(ready_only: bool = False) -> Dict[str, Any]:
    """
    Return bot metadata for the UI (personas, WS prefixes, readiness).
    """
    bots = load_bots_meta(filter_ready=ready_only)
    return {"bots": bots, "count": len(bots)}
