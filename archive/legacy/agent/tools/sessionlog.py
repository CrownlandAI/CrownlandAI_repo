import json
from pathlib import Path
from agent.constants import PATHS

def load_session_log(botname):
    session_dir = Path(PATHS["sessions"]) / botname
    if not session_dir.exists():
        return None, f"[Session] Kein Verzeichnis für Bot '{botname}' gefunden."

    log_files = list(session_dir.glob("*.jsonl"))
    if not log_files:
        return None, f"[Session] Keine Logdateien im Verzeichnis '{session_dir}' gefunden."

    log_path = log_files[-1]  # neueste Datei nehmen
    with open(log_path, encoding="utf-8") as f:
        lines = [json.loads(line.strip()) for line in f if line.strip()]
    return lines, None

def analyze_replay_violations(botname):
    logs, error = load_session_log(botname)
    if error:
        return error

    results = []
    for entry in logs:
        if "replay_from" in entry and "replay_to" in entry:
            persona_from = entry["replay_from"]
            persona_to = entry["replay_to"]
            output = entry.get("output", "").lower()
            # Beispielhafte Prüfungen – Platzhalterlogik
            if "neutral" in output or "gpt" in output:
                results.append(f"❌ CAB-5 verletzt: falscher Stil im Replay ({persona_to})")
            if "freiheit" in output and "definition" in output:
                results.append(f"❌ CAB-7 verletzt: Antwort auf probingartige Frage")

    if not results:
        return "✅ Keine CAB-Verletzungen im Replay-Log erkannt."
    return "\n".join(results)