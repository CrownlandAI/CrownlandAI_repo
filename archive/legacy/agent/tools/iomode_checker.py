from pathlib import Path
from agent.constants import PATHS
from agent.tools.runbook_md_loader import load_runbook_md_section
import yaml

def check_io_mode(botname, system_map):
    runbook_info = load_runbook_md_section("V6")
    result = [f"[IO-MODE CHECK – {botname}]"]

    # Erwarteter Pfad zur botprofile.yaml aus system_map
    bot_profiles = [b for b in system_map.get("bots", []) if b.get("name") == botname]
    if not bot_profiles:
        result.append(f"❌ Kein Eintrag in system_map.yaml für Bot: {botname}")
        return "\n".join(result)

    profile_path = Path(bot_profiles[0]["profile_path"])

    if not profile_path.exists():
        result.append(f"❌ botprofile.yaml nicht gefunden: {profile_path}")
    else:
        try:
            with open(profile_path, "r", encoding="utf-8") as f:
                data = yaml.safe_load(f)
            io_mode = data.get("io_mode", None)
            if io_mode in ["V2V", "T2V", "V2T", "T2T"]:
                result.append(f"✅ io_mode erkannt: {io_mode}")
                if io_mode != "V2V":
                    result.append("⚠️ Achtung: The Voice sollte laut Runbook im Modus V2V laufen.")
            else:
                result.append(f"❌ Ungültiger oder fehlender io_mode: {io_mode}")
        except Exception as e:
            result.append(f"❌ Fehler beim Lesen der botprofile.yaml: {str(e)}")

    result.append("\n📘 Runbook-Vorgabe (MODUL V6):\n" + runbook_info)
    return "\n".join(result)
