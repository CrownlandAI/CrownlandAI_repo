import os
import json
import glob
from pathlib import Path

from backend.core.paths import SESSIONS_ROOT

def check_session_logs(botname: str) -> dict:
    result = {
        "module": "M9",
        "bot": botname,
        "status": "UNKNOWN",
        "details": [],
    }

    session_dir = str(Path(SESSIONS_ROOT) / botname)
    if not os.path.exists(session_dir):
        result["status"] = "ERROR"
        result["details"].append(f"❌ Session-Verzeichnis fehlt: {session_dir}")
        return result

    files = sorted(glob.glob(os.path.join(session_dir, "*.jsonl")))
    if not files:
        result["status"] = "WARN"
        result["details"].append("⚠️ Keine .jsonl-Sitzungsdateien gefunden.")
        return result

    result["details"].append(f"✅ {len(files)} Sitzungsdatei(en) gefunden.")

    valid_lines = 0
    total_lines = 0
    incomplete = 0

    for file in files:
        try:
            with open(file, "r", encoding="utf-8") as f:
                for line in f:
                    total_lines += 1
                    try:
                        entry = json.loads(line.strip())
                        if not isinstance(entry, dict):
                            continue
                        fields = ["timestamp", "persona", "input", "response"]
                        if all(k in entry for k in fields):
                            valid_lines += 1
                        else:
                            incomplete += 1
                    except Exception:
                        continue
        except Exception as e:
            result["details"].append(f"❌ Fehler beim Lesen von {file}: {str(e)}")

    result["details"].append(f"🔎 {valid_lines}/{total_lines} Zeilen vollständig lesbar mit allen Kernfeldern.")
    if valid_lines == 0:
        result["status"] = "ERROR"
        result["details"].append("❌ Keine gültigen Session-Einträge mit allen Pflichtfeldern gefunden.")
    elif incomplete > 0:
        result["status"] = "WARN"
        result["details"].append(f"⚠️ {incomplete} Zeile(n) unvollständig.")
    else:
        result["status"] = "OK"

    return result
