import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.bots import blueprint  # noqa: E402


def _write(path: Path, content: str = "placeholder") -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def _minimal_config(root: Path) -> dict:
    prompts = root / "bots" / "demo" / "prompts"
    _write(prompts / "demo_systemprompt.md")
    _write(prompts / "demo_persona_profile.yaml")
    _write(prompts / "demo_hashes.yaml")
    _write(prompts / "demo_voice_map.yaml")
    _write(prompts / "demo_embedding_index.yaml")
    _write(prompts / "demo_embedding_plan.yaml")
    _write(prompts.parent / ".status", "ready")
    (root / "data" / "fallbacks").mkdir(parents=True, exist_ok=True)
    (root / "data" / "preloads" / "demo").mkdir(parents=True, exist_ok=True)
    return {
        "prompts_dir": "bots/demo/prompts",
        "systemprompt": "bots/demo/prompts/demo_systemprompt.md",
        "persona_profile": "bots/demo/prompts/demo_persona_profile.yaml",
        "hashes_file": "bots/demo/prompts/demo_hashes.yaml",
        "voice_map": "bots/demo/prompts/demo_voice_map.yaml",
        "embeddings_index": "bots/demo/prompts/demo_embedding_index.yaml",
        "embedding_plan": "bots/demo/prompts/demo_embedding_plan.yaml",
        "fallbacks_dir": "data/fallbacks",
        "preloads_dir": "data/preloads/demo",
    }


def test_blueprint_validates_required_paths(tmp_path):
    cfg = _minimal_config(tmp_path)
    bp = blueprint.blueprint_from_mapping(
        "demo",
        cfg,
        root=tmp_path,
        require_ready=True,
        check_files=True,
    )

    assert bp.ready is True
    assert bp.status == "ready"
    assert bp.config.prompts_dir == (tmp_path / "bots" / "demo" / "prompts")
    assert bp.config.fallbacks_dir == (tmp_path / "data" / "fallbacks")
    assert bp.config.preloads_dir == (tmp_path / "data" / "preloads" / "demo")


def test_blueprint_missing_files_raise(tmp_path):
    cfg = _minimal_config(tmp_path)
    missing = Path("bots/demo/prompts/demo_persona_profile.yaml")
    (tmp_path / missing).unlink()

    with pytest.raises(blueprint.BlueprintValidationError) as exc:
        blueprint.blueprint_from_mapping("demo", cfg, root=tmp_path, require_ready=True, check_files=True)

    assert "persona_profile" in str(exc.value)


def test_blueprint_requires_ready_gate(tmp_path):
    cfg = _minimal_config(tmp_path)
    _write(tmp_path / "bots" / "demo" / ".status", "draft")

    bp = blueprint.blueprint_from_mapping("demo", cfg, root=tmp_path, require_ready=False, check_files=True)
    assert bp.ready is False
    assert bp.status == "draft"

    with pytest.raises(blueprint.BlueprintValidationError):
        blueprint.blueprint_from_mapping("demo", cfg, root=tmp_path, require_ready=True, check_files=True)
