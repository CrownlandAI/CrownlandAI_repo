from pathlib import Path
from agent.constants import PATHS
from agent.tools.runbook_md_loader import load_runbook_md_section

def check_frontend(botname: str) -> str:
    runbook_info = load_runbook_md_section("M8")
    result = [f"[FRONTEND-CHECK – {botname}]"]

    frontend_path = Path(PATHS["frontend"]) / botname / "index.html"

    if not frontend_path.exists():
        result.append("❌ Frontend-Datei fehlt: index.html nicht gefunden.")
        result.append("\n📘 Runbook-Vorgabe (MODUL M8):\n" + runbook_info)
        return "\n".join(result)

    try:
        content = frontend_path.read_text(encoding="utf-8")
    except Exception as e:
        result.append(f"❌ Fehler beim Lesen von index.html: {str(e)}")
        result.append("\n📘 Runbook-Vorgabe (MODUL M8):\n" + runbook_info)
        return "\n".join(result)

    if len(content) < 5000:
        result.append(f"⚠️ index.html ist ungewöhnlich klein ({len(content)} Bytes).")

    # Mindestmerkmale: mindestens 2 von 3 vorhanden
    signals = {
        "persona": any(tag in content.lower() for tag in ["persona", "persona-select"]),
        "interrupt": "interrupt" in content.lower(),
        "ptt": any(tag in content.lower() for tag in ["push-to-talk", "ptt"])
    }

    signal_count = sum(1 for val in signals.values() if val)

    if signal_count >= 2:
        result.append(f"✅ Mindeststandard erfüllt: {signal_count}/3 Frontend-Komponenten gefunden.")
    else:
        result.append(f"❌ Unzureichend: Nur {signal_count}/3 Mindestkomponenten gefunden.")
        for key, found in signals.items():
            if not found:
                result.append(f"❌ fehlt: {key}")

    result.append("\n📘 Runbook-Vorgabe (MODUL M8):\n" + runbook_info)
    return "\n".join(result)
