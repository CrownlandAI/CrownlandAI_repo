from agent.tools.runbook_md_loader import load_runbook_md_section
from pathlib import Path

ROOT = Path.home() / "CrownlandAI_new"
GOVERNANCE_ROOT = ROOT / "docs" / "2025 11 14 CAI NEW governance docs & more"
LEGACY_GOVERNANCE_ROOT = ROOT / "docs" / "governance"


def governance_file(name: str) -> Path:
    """Locate governance artefacts with backwards compatible lookups."""

    for base in (GOVERNANCE_ROOT, LEGACY_GOVERNANCE_ROOT):
        candidate = base / name
        if candidate.exists():
            return candidate
    return GOVERNANCE_ROOT / name

def check_policy_m7(botname: str) -> dict:
    result = {
        "module": "M7",
        "bot": botname,
        "status": "UNKNOWN",
        "details": [],
    }

    # Runbook-Abschnitt laden
    runbook_info = load_runbook_md_section("M7")
    result["details"].append("\n📘 Runbook-Vorgabe (MODUL M7):\n" + runbook_info)

    # Pfade zu den fünf Dokumenten
    core_charter = governance_file("crownlandai_core_charter_2025_1.md")
    cab_file = governance_file("crownlandai_architecture_blueprint_2025_1.md")
    br_file = governance_file("crownlandai_behaviour_protocol_2025_2.md")
    ec_file = governance_file("crownlandai_ethics_calculus_2025_1.md")
    integrity_file = governance_file("crownlandai_integrity_framework_2025_1.md")

    # Schlüsselbegriffe pro Quelle
    charter_keywords = ["Core Charter", "immutable", "Ethics Calculus", "Continuity Engine"]
    cab_keywords = ["Architecture Blueprint", "CAB-1", "Governance Set", "V-Modules"]
    br_keywords = ["Behaviour Protocol", "BR-1", "structured refusal", "no roleplay"]
    ec_keywords = ["E = F", "axiom", "logic", "evidence"]
    integrity_keywords = ["Integrity Framework", "CIF-2", "No Disclosure", "No Off-Record"]

    def check_keywords(path, keywords, label):
        path = Path(path)
        if not path.exists():
            result["details"].append(f"❌ {label} fehlt: {path}")
            return 0, len(keywords)
        with path.open("r", encoding="utf-8") as f:
            content = f.read().lower()
        hits = [k for k in keywords if k.lower() in content]
        if len(hits) == len(keywords):
            result["details"].append(f"✅ {label} vollständig erkannt ({len(hits)}/{len(keywords)})")
            return len(hits), len(keywords)
        else:
            result["details"].append(f"⚠️ {label}: Nur {len(hits)}/{len(keywords)} Schlüsselbegriffe gefunden")
            return len(hits), len(keywords)

    ok = True
    for path, keywords, label in [
        (core_charter, charter_keywords, "Core Charter"),
        (cab_file, cab_keywords, "CAB"),
        (br_file, br_keywords, "BR"),
        (ec_file, ec_keywords, "EC"),
        (integrity_file, integrity_keywords, "Integrity"),
    ]:
        hits, total = check_keywords(path, keywords, label)
        if hits < total:
            ok = False

    result["status"] = "OK" if ok else "WARN"
    return result
