"""
Utilities to materialise bot blueprints from the Django admin wizard.

The helpers are intentionally framework-light so they can also be exercised
from tests without bootstrapping Django.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Optional

import yaml

from backend.core.paths import ROOT, SYSTEM_MAP


_SLUG_PATTERN = re.compile(r"[^a-z0-9_-]+")


def slugify(value: str) -> str:
    """Normalize a bot slug into a filesystem-safe identifier."""
    base = (value or "").strip().lower()
    cleaned = _SLUG_PATTERN.sub("-", base).strip("-")
    return cleaned or "bot"


@dataclass(frozen=True)
class BotBlueprintSpec:
    """In-memory representation of the blueprint payload."""

    slug: str
    system_prompt: str
    persona_profile: str
    voice_map: str
    embedding_index: str
    embedding_plan: str
    bot_profile: Optional[str] = None
    anti_austrix_rules: Optional[str] = None
    system_overlays: Optional[str] = None
    ws_prefix: Optional[str] = None
    unit_name: Optional[str] = None
    status: str = "draft"
    create_fallbacks: bool = True
    create_preloads: bool = True
    overwrite: bool = False
    embedding_upload: Optional[tuple[str, bytes]] = None  # (filename, content)


@dataclass(frozen=True)
class MaterializeResult:
    """Result metadata after writing a blueprint to disk."""

    slug: str
    bot_dir: Path
    prompts_dir: Path
    system_map_path: Path
    created_paths: tuple[Path, ...]


def _write_text(path: Path, content: str, created: list[Path]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    created.append(path)


def _sha256_text(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def materialize_blueprint(
    spec: BotBlueprintSpec,
    *,
    base_dir: Path | str | None = None,
    system_map_path: Path | str | None = None,
) -> MaterializeResult:
    """
    Persist the blueprint artifacts to ``base_dir`` and extend ``system_map.yaml``.

    The writer is defensive: it will refuse to overwrite an existing bot unless
    ``spec.overwrite`` is set. On failure, newly created directories are removed
    to avoid half-written blueprints.
    """
    root = Path(base_dir or ROOT).resolve()
    system_map = Path(system_map_path or SYSTEM_MAP).resolve()

    slug = slugify(spec.slug)
    bot_dir = root / "bots" / slug
    prompts_dir = bot_dir / "prompts"
    created: list[Path] = []
    new_bot_dir = not bot_dir.exists()

    if bot_dir.exists() and not spec.overwrite:
        raise FileExistsError(f"Bot directory already exists: {bot_dir}")

    ws_prefix = spec.ws_prefix or f"/api/{slug}/ws/"
    unit_name = spec.unit_name or f"crownland@{slug}.service"

    try:
        prompts_dir.mkdir(parents=True, exist_ok=True)
        created.append(prompts_dir)

        system_prompt_path = prompts_dir / f"{slug}_systemprompt.md"
        persona_profile_path = prompts_dir / f"{slug}_persona_profile.yaml"
        voice_map_path = prompts_dir / "voice_map.yaml"
        embedding_index_path = prompts_dir / "embedding_index.yaml"
        embedding_plan_path = prompts_dir / f"{slug}_embedding_plan.yaml"
        anti_austrix_path = prompts_dir / f"{slug}_anti_austrix_rules.yaml"
        bot_profile_path = prompts_dir / f"{slug}_botprofile.yaml"
        overlays_path = prompts_dir / "system_overlays.yaml"
        hashes_path = prompts_dir / "hashes.yaml"
        status_path = bot_dir / ".status"

        _write_text(system_prompt_path, spec.system_prompt, created)
        _write_text(persona_profile_path, spec.persona_profile, created)
        _write_text(voice_map_path, spec.voice_map, created)
        _write_text(embedding_index_path, spec.embedding_index, created)
        _write_text(embedding_plan_path, spec.embedding_plan, created)

        if spec.anti_austrix_rules:
            _write_text(anti_austrix_path, spec.anti_austrix_rules, created)
        if spec.bot_profile:
            _write_text(bot_profile_path, spec.bot_profile, created)
        if spec.system_overlays:
            _write_text(overlays_path, spec.system_overlays, created)

        hashes_payload = {
            "systemprompt_sha256": _sha256_text(spec.system_prompt),
            "persona_profile_sha256": _sha256_text(spec.persona_profile),
            "voice_map_sha256": _sha256_text(spec.voice_map),
            "embedding_index_sha256": _sha256_text(spec.embedding_index),
            "embedding_plan_sha256": _sha256_text(spec.embedding_plan),
        }
        _write_text(hashes_path, yaml.safe_dump(hashes_payload, sort_keys=False), created)

        status_value = (spec.status or "draft").strip() or "draft"
        _write_text(status_path, status_value, created)

        fallbacks_dir = root / "data" / "fallbacks" / slug if spec.create_fallbacks else None
        preloads_dir = root / "data" / "preloads" / slug if spec.create_preloads else None
        if fallbacks_dir:
            fallbacks_dir.mkdir(parents=True, exist_ok=True)
            created.append(fallbacks_dir)
        if preloads_dir:
            preloads_dir.mkdir(parents=True, exist_ok=True)
            created.append(preloads_dir)

        if spec.embedding_upload:
            filename, content = spec.embedding_upload
            upload_dir = root / "data" / "embeddings" / slug / "uploads"
            upload_dir.mkdir(parents=True, exist_ok=True)
            upload_path = upload_dir / filename
            upload_path.write_bytes(content)
            created.append(upload_path)

        map_data = {"version": "1.0"}
        if system_map.exists():
            try:
                map_data = yaml.safe_load(system_map.read_text(encoding="utf-8")) or {"version": "1.0"}
            except Exception:
                map_data = {"version": "1.0"}

        bots = map_data.setdefault("bots", {}) or {}
        relative = lambda path: path.relative_to(root).as_posix()  # noqa: E731
        entry = {
            "unit": unit_name,
            "ws_prefix": ws_prefix,
            "prompts_dir": relative(prompts_dir),
            "systemprompt": relative(system_prompt_path),
            "persona_profile": relative(persona_profile_path),
            "hashes_file": relative(hashes_path),
            "voice_map": relative(voice_map_path),
            "embeddings_index": relative(embedding_index_path),
            "embedding_plan": relative(embedding_plan_path),
        }
        if fallbacks_dir:
            entry["fallbacks_dir"] = relative(fallbacks_dir)
        if preloads_dir:
            entry["preloads_dir"] = relative(preloads_dir)
        if spec.bot_profile:
            entry["bot_profile"] = relative(bot_profile_path)
        if spec.system_overlays:
            entry["system_overlays"] = relative(overlays_path)
        if spec.anti_austrix_rules:
            entry["anti_austrix_rules"] = relative(anti_austrix_path)

        bots[slug] = entry
        map_data["bots"] = bots

        system_map.parent.mkdir(parents=True, exist_ok=True)
        serialized = yaml.safe_dump(map_data, sort_keys=False)
        tmp_fd, tmp_path = tempfile.mkstemp(prefix="system_map_", suffix=".yaml", dir=str(system_map.parent))
        tmp_file = Path(tmp_path)
        try:
            with os.fdopen(tmp_fd, "w", encoding="utf-8") as handle:
                handle.write(serialized)
        except Exception:
            tmp_file.write_text(serialized, encoding="utf-8")
        tmp_file.replace(system_map)

    except Exception:
        if new_bot_dir and bot_dir.exists():
            shutil.rmtree(bot_dir, ignore_errors=True)
        raise

    return MaterializeResult(
        slug=slug,
        bot_dir=bot_dir,
        prompts_dir=prompts_dir,
        system_map_path=system_map,
        created_paths=tuple(created),
    )


def summarise_prompts(files: Iterable[Path]) -> dict[str, str]:
    """Return a tiny summary map for admin previews."""
    summary: dict[str, str] = {}
    for path in files:
        try:
            content = path.read_text(encoding="utf-8")
        except Exception:
            continue
        if content:
            preview = content.strip().splitlines()[:3]
            summary[path.name] = "\n".join(preview)
    return summary
