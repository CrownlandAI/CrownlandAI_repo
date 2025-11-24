import sys
from pathlib import Path

import pytest
import yaml
from fastapi import FastAPI
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.api import bots as bots_api  # noqa: E402
from server.crownland_site.botbuilder.services import (  # noqa: E402
    BotBlueprintSpec,
    materialize_blueprint,
)


def _write(path: Path, content: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(content, encoding="utf-8")
    return path


def test_materialize_blueprint_writes_assets(tmp_path):
    target_map = tmp_path / "env" / "system_map.yaml"
    spec = BotBlueprintSpec(
        slug="demo-bot",
        system_prompt="# system\ncontent",
        persona_profile="personas:\n  demo:\n    output_mode: voice\n    allow_web_search: true",
        voice_map="personas:\n  demo:\n    voice_id: abc123",
        embedding_index="sources: []",
        embedding_plan="plan: []",
        bot_profile="allow_web_search: true\ncapabilities: [realtime_web_search]",
        anti_austrix_rules="rules: []",
        system_overlays="overlays: []",
    )
    result = materialize_blueprint(spec, base_dir=tmp_path, system_map_path=target_map)

    system_prompt_path = tmp_path / "bots" / "demo-bot" / "prompts" / "demo-bot_systemprompt.md"
    status_path = tmp_path / "bots" / "demo-bot" / ".status"
    assert system_prompt_path.read_text(encoding="utf-8").startswith("# system")
    assert status_path.read_text(encoding="utf-8").strip() == "draft"

    system_map = yaml.safe_load(target_map.read_text(encoding="utf-8"))
    entry = system_map["bots"]["demo-bot"]
    assert entry["ws_prefix"] == "/api/demo-bot/ws/"
    assert (tmp_path / entry["systemprompt"]).is_file()
    assert (tmp_path / entry["embedding_index"]).is_file()
    # fallbacks/preloads created
    assert (tmp_path / entry["fallbacks_dir"]).is_dir()
    assert (tmp_path / entry["preloads_dir"]).is_dir()


def test_bots_meta_reads_personas(tmp_path, monkeypatch):
    # Prepare minimal on-disk bot assets + system_map
    prompts_dir = tmp_path / "bots" / "demo" / "prompts"
    _write(prompts_dir / "demo_systemprompt.md", "system")
    _write(prompts_dir / "demo_persona_profile.yaml", "personas:\n  demo:\n    name: Demo\n    output_mode: text\n    allow_web_search: false")
    _write(prompts_dir / "hashes.yaml", "systemprompt_sha256: 1\npersona_profile_sha256: 2\nvoice_map_sha256: 3\nembedding_index_sha256: 4")
    _write(prompts_dir / "voice_map.yaml", "personas: {}")
    _write(prompts_dir / "embedding_index.yaml", "sources: []")
    _write(prompts_dir / "demo_embedding_plan.yaml", "plan: []")
    _write(prompts_dir.parent / ".status", "ready")

    system_map = tmp_path / "env" / "system_map.yaml"
    system_map.parent.mkdir(parents=True, exist_ok=True)
    system_map.write_text(
        yaml.safe_dump(
            {
                "bots": {
                    "demo": {
                        "ws_prefix": "/api/demo/ws/",
                        "unit": "crownland@demo.service",
                        "prompts_dir": "bots/demo/prompts",
                        "systemprompt": "bots/demo/prompts/demo_systemprompt.md",
                        "persona_profile": "bots/demo/prompts/demo_persona_profile.yaml",
                        "hashes_file": "bots/demo/prompts/hashes.yaml",
                        "voice_map": "bots/demo/prompts/voice_map.yaml",
                        "embeddings_index": "bots/demo/prompts/embedding_index.yaml",
                        "embedding_plan": "bots/demo/prompts/demo_embedding_plan.yaml",
                        "fallbacks_dir": "data/fallbacks/demo",
                        "preloads_dir": "data/preloads/demo",
                    }
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(bots_api, "SYSTEM_MAP", system_map)
    monkeypatch.setattr(bots_api, "ROOT", tmp_path)

    app = FastAPI()
    app.include_router(bots_api.router, prefix="")
    client = TestClient(app)

    resp = client.get("/bots/meta")
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["count"] == 1
    bot = payload["bots"][0]
    assert bot["slug"] == "demo"
    assert bot["status"] == "ready"
    assert bot["personas"][0]["slug"] == "demo"
    assert bot["personas"][0]["output_mode"] == "text"


def test_bots_meta_ready_only_filters(tmp_path, monkeypatch):
    system_map = tmp_path / "env" / "system_map.yaml"
    prompts_a = tmp_path / "bots" / "ready" / "prompts"
    prompts_b = tmp_path / "bots" / "draft" / "prompts"
    _write(prompts_a / "hashes.yaml", "systemprompt_sha256: 1\npersona_profile_sha256: 2\nvoice_map_sha256: 3\nembedding_index_sha256: 4")
    _write(prompts_b / "hashes.yaml", "systemprompt_sha256: 1\npersona_profile_sha256: 2\nvoice_map_sha256: 3\nembedding_index_sha256: 4")
    _write(prompts_a.parent / ".status", "ready")
    _write(prompts_b.parent / ".status", "draft")

    system_map.parent.mkdir(parents=True, exist_ok=True)
    system_map.write_text(
        yaml.safe_dump(
            {
                "bots": {
                    "ready": {
                        "ws_prefix": "/api/ready/ws/",
                        "prompts_dir": str(prompts_a),
                        "systemprompt": str(prompts_a / "systemprompt.md"),
                        "persona_profile": str(prompts_a / "persona.yaml"),
                        "hashes_file": str(prompts_a / "hashes.yaml"),
                        "voice_map": str(prompts_a / "voice_map.yaml"),
                        "embeddings_index": str(prompts_a / "embedding_index.yaml"),
                        "embedding_plan": str(prompts_a / "embedding_plan.yaml"),
                    },
                    "draft": {
                        "ws_prefix": "/api/draft/ws/",
                        "prompts_dir": str(prompts_b),
                        "systemprompt": str(prompts_b / "systemprompt.md"),
                        "persona_profile": str(prompts_b / "persona.yaml"),
                        "hashes_file": str(prompts_b / "hashes.yaml"),
                        "voice_map": str(prompts_b / "voice_map.yaml"),
                        "embeddings_index": str(prompts_b / "embedding_index.yaml"),
                        "embedding_plan": str(prompts_b / "embedding_plan.yaml"),
                    },
                }
            },
            sort_keys=False,
        ),
        encoding="utf-8",
    )

    monkeypatch.setattr(bots_api, "SYSTEM_MAP", system_map)
    monkeypatch.setattr(bots_api, "ROOT", tmp_path)

    app = FastAPI()
    app.include_router(bots_api.router, prefix="")
    client = TestClient(app)

    resp = client.get("/bots/meta", params={"ready_only": True})
    assert resp.status_code == 200
    payload = resp.json()
    assert payload["count"] == 1
    assert payload["bots"][0]["slug"] == "ready"
