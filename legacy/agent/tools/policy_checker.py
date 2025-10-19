from agent.tools.runbook_md_loader import load_runbook_md_section
import os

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

    # Pfade zu den drei Dokumenten
    cab_file = "CAB_1.2_EN.txt"
    br_file = "Crownbot-Behaviour_1.2_EN.txt"
    ec_file = "crownland-ethics-core_EN.txt"

    # Schlüsselbegriffe pro Quelle
    cab_keywords = ["CAB-5", "HOLD", "fallback", "deterministic", "persona", "no retry"]
    br_keywords = ["BR-5", "BR-15", "roleplay", "probe", "structured refusal", "off-domain", "anti-probe"]
    ec_keywords = ["ethics", "logic", "scientific", "truth", "equal", "no simulation", "filter", "evidence"]

    def check_keywords(path, keywords, label):
        if not os.path.exists(path):
            result["details"].append(f"❌ {label} fehlt: {path}")
            return 0, len(keywords)
        with open(path, "r", encoding="utf-8") as f:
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
        (cab_file, cab_keywords, "CAB"),
        (br_file, br_keywords, "BR"),
        (ec_file, ec_keywords, "EC")
    ]:
        hits, total = check_keywords(path, keywords, label)
        if hits < total:
            ok = False

    result["status"] = "OK" if ok else "WARN"
    return result
