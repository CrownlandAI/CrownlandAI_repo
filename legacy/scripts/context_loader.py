import os
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[1].parent
LEGACY_AGENT_DIR = ROOT / "legacy" / "agent"

load_dotenv(dotenv_path=ROOT / "config" / ".env")


def load_context(yaml_path: str = "legacy/agent/agent_context.yaml"):
    path = Path(yaml_path)

    if not path.exists():
        fallback = LEGACY_AGENT_DIR / "agent_context.yaml"
        if fallback.exists():
            path = fallback
        else:
            raise FileNotFoundError(f"Konfigurationsdatei nicht gefunden: {yaml_path} oder {fallback}")

    with path.open("r", encoding="utf-8") as f:
        ctx = yaml.safe_load(f)

    deployment = ctx.get("deployment", {})
    for key, val in deployment.items():
        if key.startswith("OPENAI") or key.endswith("_KEY"):
            os.environ[key] = val
    return ctx
