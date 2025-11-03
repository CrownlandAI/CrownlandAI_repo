import sys
import glob
import json
from pathlib import Path

ROOT = Path("/home/ubuntu/CrownlandAI_new")
GOVERNANCE = ROOT / "docs" / "governance"
LEGACY_CAB = ROOT / "CAB"
PROMPTS = ROOT / "bots" / "thevoice" / "prompts"
EMBED = ROOT / "data" / "embeddings" / "thevoice"


def governance_file(name: str) -> Path:
    """Return governance artefact path preferring docs/governance/ with CAB/ fallback."""

    for base in (GOVERNANCE, LEGACY_CAB):
        candidate = base / name
        if candidate.exists():
            return candidate
    return GOVERNANCE / name


required_files = [
    governance_file("CAB_1.2_EN.txt"),
    governance_file("Crownbot-Behaviour_1.2_EN.txt"),
    governance_file("crownland-ethics-core_EN.txt"),
    PROMPTS / "thevoice_1.0_systemprompt.md",
    PROMPTS / "thevoice_1.0_persona-profile.md",
    PROMPTS / "thevoice_1.0_botprofile.yaml",
    EMBED / "embedding_index.yaml",
]

missing = [
    str(path)
    for path in required_files
    if not (path.is_file() and path.stat().st_size > 0)
]

zip_candidates = sorted(glob.glob(str(EMBED / "*.zip")))
if not zip_candidates:
    missing.append(str(EMBED / "*.zip"))

if missing:
    print("HOLD — fehlend: " + ", ".join(missing))
    sys.exit(2)

print(json.dumps({"M1": "ok", "zips": zip_candidates}, ensure_ascii=False))
