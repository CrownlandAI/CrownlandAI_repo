import os
import yaml
from pathlib import Path
from dotenv import load_dotenv
load_dotenv(dotenv_path="config/.env")

def load_context(yaml_path="agent_context.yaml"):
    path = Path(yaml_path)

    # Fallback: agent/agent_context.yaml
    if not path.exists():
        fallback = Path("agent") / "agent_context.yaml"
        if fallback.exists():
            path = fallback
        else:
            raise FileNotFoundError(f"Konfigurationsdatei nicht gefunden: {yaml_path} oder {fallback}")

    with open(path, "r", encoding="utf-8") as f:
        ctx = yaml.safe_load(f)

    deployment = ctx.get("deployment", {})
    for key, val in deployment.items():
        if key.startswith("OPENAI") or key.endswith("_KEY"):
            os.environ[key] = val
    return ctx
