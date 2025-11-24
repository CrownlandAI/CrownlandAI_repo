"""Bot blueprint validation helpers.

The blueprint represents the SSOT for bot assets (prompts, persona profiles,
hashes, voice maps, embedding index/plan). It validates the mandatory fields
from ``env/system_map.yaml`` or an ad-hoc config and enforces the ``.status``
gate to keep incomplete bots out of production.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any, Mapping, Optional

from pydantic import BaseModel, Field, ValidationError, model_validator

from backend.core.paths import ROOT, get_bot_paths

_MANDATORY_FIELDS = (
    "prompts_dir",
    "systemprompt",
    "persona_profile",
    "hashes_file",
    "voice_map",
    "embeddings_index",
    "embedding_plan",
)


class BlueprintValidationError(ValueError):
    """Raised when a bot blueprint is incomplete or invalid."""

    def __init__(self, slug: str, reasons: list[str]):
        self.slug = slug
        self.reasons = reasons
        joined = ", ".join(reasons)
        super().__init__(f"Blueprint for '{slug}' invalid: {joined}")


class BotBlueprintModel(BaseModel):
    """Pydantic view on the blueprint config with resolved paths."""

    slug: str
    root_dir: Path = Field(default=ROOT, exclude=True)
    prompts_dir: Path
    systemprompt: Path
    persona_profile: Path
    hashes_file: Path
    voice_map: Path
    embeddings_index: Path
    embedding_plan: Path
    fallbacks_dir: Optional[Path] = None
    preloads_dir: Optional[Path] = None
    status_file: Optional[Path] = None

    model_config = {
        "arbitrary_types_allowed": True,
    }

    @model_validator(mode="before")
    @classmethod
    def _resolve_paths(cls, data: Any) -> dict[str, Any]:
        raw = dict(data or {})
        root_dir = Path(raw.get("root_dir") or ROOT)
        raw["root_dir"] = root_dir

        def _resolve(value: Any) -> Optional[Path]:
            if value is None:
                return None
            path = Path(value)
            if not path.is_absolute():
                path = (root_dir / path).resolve()
            return path

        for key in (
            "prompts_dir",
            "systemprompt",
            "persona_profile",
            "hashes_file",
            "voice_map",
            "embeddings_index",
            "embedding_plan",
            "fallbacks_dir",
            "preloads_dir",
            "status_file",
        ):
            if key in raw:
                raw[key] = _resolve(raw.get(key))
        if not raw.get("status_file") and raw.get("prompts_dir"):
            raw["status_file"] = Path(raw["prompts_dir"]).parent / ".status"
        return raw

    def required_paths(self) -> dict[str, Path]:
        return {
            "prompts_dir": self.prompts_dir,
            "systemprompt": self.systemprompt,
            "persona_profile": self.persona_profile,
            "hashes_file": self.hashes_file,
            "voice_map": self.voice_map,
            "embeddings_index": self.embeddings_index,
            "embedding_plan": self.embedding_plan,
            "status_file": self.status_file,
        }


@dataclass(frozen=True)
class BotBlueprint:
    slug: str
    config: BotBlueprintModel
    status: Optional[str]
    ready: bool
    missing_files: tuple[str, ...]


def _from_config(slug: str, config: Mapping[str, Any], root: Path | None = None) -> BotBlueprintModel:
    """Instantiate the model from an arbitrary config mapping."""
    data = {field: config.get(field) for field in _MANDATORY_FIELDS}
    data["fallbacks_dir"] = config.get("fallbacks_dir")
    data["preloads_dir"] = config.get("preloads_dir")
    data["status_file"] = config.get("status_file")
    data["slug"] = slug
    data["root_dir"] = root or ROOT
    return BotBlueprintModel(**data)


def _validate_model(
    model: BotBlueprintModel,
    *,
    require_ready: bool,
    check_files: bool,
) -> BotBlueprint:
    missing: list[str] = []
    status_text: Optional[str] = None
    ready = False

    if check_files:
        for key, path in model.required_paths().items():
            if not path:
                missing.append(f"{key}:missing")
                continue
            if key == "prompts_dir":
                if not path.is_dir():
                    missing.append(f"{key}:{path}")
            else:
                if not path.is_file():
                    missing.append(f"{key}:{path}")
        if model.fallbacks_dir and not model.fallbacks_dir.is_dir():
            missing.append(f"fallbacks_dir:{model.fallbacks_dir}")
        if model.preloads_dir and not model.preloads_dir.is_dir():
            missing.append(f"preloads_dir:{model.preloads_dir}")

    status_file = model.status_file
    if status_file and status_file.is_file():
        try:
            status_text = status_file.read_text(encoding="utf-8").strip()
        except Exception:
            status_text = None
        ready = status_text == "ready"
    elif check_files:
        missing.append(f"status_file:{status_file}")

    reasons: list[str] = []
    if require_ready and not ready:
        reasons.append("status_not_ready")
    reasons.extend(missing)

    if reasons:
        raise BlueprintValidationError(model.slug, reasons)

    return BotBlueprint(
        slug=model.slug,
        config=model,
        status=status_text,
        ready=ready,
        missing_files=tuple(missing),
    )


def load_bot_blueprint(
    bot: str,
    *,
    require_ready: bool = False,
    check_files: bool = True,
) -> BotBlueprint:
    """
    Load and validate a bot blueprint from ``env/system_map.yaml``.

    This resolves relative paths against ``backend.core.paths.ROOT`` and ensures
    that the mandatory files exist. Set ``require_ready=True`` to enforce the
    ``.status`` gate.
    """
    bp = get_bot_paths(bot)
    model = BotBlueprintModel(
        slug=bp.name,
        prompts_dir=bp.prompts_dir,
        systemprompt=bp.systemprompt,
        persona_profile=bp.persona_profile,
        hashes_file=bp.hashes_file,
        voice_map=bp.voice_map,
        embeddings_index=bp.embeddings_index,
        embedding_plan=bp.embedding_plan,
        fallbacks_dir=bp.fallbacks_dir,
        preloads_dir=bp.preloads_dir,
    )
    return _validate_model(model, require_ready=require_ready, check_files=check_files)


def blueprint_from_mapping(
    slug: str,
    config: Mapping[str, Any],
    *,
    root: Path | None = None,
    require_ready: bool = False,
    check_files: bool = True,
) -> BotBlueprint:
    """
    Validate a blueprint from an ad-hoc mapping (useful for tests or admin UI).
    """
    try:
        model = _from_config(slug, config, root=root)
    except ValidationError as exc:
        raise BlueprintValidationError(slug, [str(exc)]) from exc
    return _validate_model(model, require_ready=require_ready, check_files=check_files)
