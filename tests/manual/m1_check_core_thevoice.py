import sys
import json
from pathlib import Path

ROOT = Path("/home/ubuntu/CrownlandAI_new")
GOVERNANCE = ROOT / "docs" / "2025 11 14 CAI NEW governance docs & more"
LEGACY_GOVERNANCE = ROOT / "docs" / "governance"
PROMPTS = ROOT / "bots" / "thevoice" / "TheVoice System Files"
EMBED_INDEX_DIR = PROMPTS


def governance_file(name: str) -> Path:
    """Return governance artefact path preferring the 2025-11-14 drop with legacy fallback."""

    for base in (GOVERNANCE, LEGACY_GOVERNANCE):
        candidate = base / name
        if candidate.exists():
            return candidate
    return GOVERNANCE / name


required_files = [
    governance_file("crownlandai_core_charter_2025_1.md"),
    governance_file("crownlandai_architecture_blueprint_2025_1.md"),
    governance_file("crownlandai_ethics_calculus_2025_1.md"),
    governance_file("crownlandai_behaviour_protocol_2025_2.md"),
    governance_file("crownlandai_integrity_framework_2025_1.md"),
    PROMPTS / "thevoice_1.0_systemprompt.md",
    PROMPTS / "thevoice_1.0_persona-profile.yaml",
    PROMPTS / "thevoice_1.0_botprofile.yaml",
    EMBED_INDEX_DIR / "embedding_index.yaml",
]

missing = [
    str(path)
    for path in required_files
    if not (path.is_file() and path.stat().st_size > 0)
]

if missing:
    print("HOLD — fehlend: " + ", ".join(missing))
    sys.exit(2)

print(json.dumps({"M1": "ok"}, ensure_ascii=False))
