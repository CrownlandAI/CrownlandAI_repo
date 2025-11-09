from pathlib import Path

from backend.core.paths import SESSIONS_ROOT

# Automatisch korrektes Projekt-Root bestimmen
AGENT_ROOT = Path(__file__).resolve().parents[1]

PATHS = {
    "root": AGENT_ROOT,
    "bots": AGENT_ROOT / "bots",
    "cab": AGENT_ROOT / "docs" / "governance",
    "config": AGENT_ROOT / "config",
    "scripts": AGENT_ROOT / "scripts",
    "sessions": SESSIONS_ROOT,
    "fallbacks": AGENT_ROOT / "data/fallbacks",
    "preloads": AGENT_ROOT / "data/preloads",
    "embeddings": AGENT_ROOT / "data/embeddings",
    "frontend": AGENT_ROOT / "frontend",
    "exports": AGENT_ROOT / "deploy_exports",
    "tools": AGENT_ROOT / "env/tools",
    "snapshots": AGENT_ROOT / "env/snapshots",
    "system_map": AGENT_ROOT / "env/system_map.yaml"
}
