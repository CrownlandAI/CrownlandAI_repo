"""Dynamic bot router loader based on ``env/system_map.yaml``."""
from __future__ import annotations

import importlib
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, List

import yaml
from fastapi import FastAPI

from backend.core.bots import blueprint as bp_utils
from backend.core.paths import ROOT, SYSTEM_MAP

log = logging.getLogger("crownland.router_loader")


@dataclass(frozen=True)
class BotRoute:
    """Routing metadata for a bot."""

    slug: str
    api_prefix: str
    ws_prefix: str
    module: str


def _derive_api_prefix(ws_prefix: str, slug: str) -> str:
    base = (ws_prefix or "").strip()
    if not base:
        return f"/api/{slug}"
    if not base.startswith("/"):
        base = "/" + base
    base = base.rstrip("/")
    if base.endswith("/ws"):
        base = base[: -len("/ws")]
    elif base.endswith("/ws/dialog"):
        base = base[: -len("/ws/dialog")]
    return base or f"/api/{slug}"


def load_bot_routes(system_map_path: Path | str = SYSTEM_MAP) -> List[BotRoute]:
    """Parse the system map and return routing specs for all configured bots."""
    path = Path(system_map_path)
    if not path.is_file():
        return []
    data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    bots = data.get("bots") or {}
    routes: list[BotRoute] = []
    for slug, cfg in bots.items():
        try:
            bp_utils.blueprint_from_mapping(
                slug,
                cfg or {},
                root=ROOT,
                require_ready=True,
                check_files=False,
            )
        except Exception as exc:  # pragma: no cover - defensive skip
            log.warning("Skipping bot %s (not ready): %s", slug, exc)
            continue
        ws_prefix = str((cfg or {}).get("ws_prefix") or f"/api/{slug}/ws/").rstrip("/") + "/"
        api_prefix = str((cfg or {}).get("api_prefix") or _derive_api_prefix(ws_prefix, slug))
        module = str((cfg or {}).get("router") or f"backend.api.{slug}")
        routes.append(BotRoute(slug=slug, api_prefix=api_prefix, ws_prefix=ws_prefix, module=module))
    return routes


def include_bot_routers(app: FastAPI, routes: Iterable[BotRoute]) -> None:
    """Include discovered bot routers on the provided FastAPI app."""
    for spec in routes:
        try:
            module = importlib.import_module(spec.module)
            router = getattr(module, "router")
        except Exception as exc:
            log.warning("Bot %s router import failed (%s)", spec.slug, exc)
            continue
        app.include_router(router, prefix=spec.api_prefix)
