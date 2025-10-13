import os
import re
import sys

# Pfad-Absicherung für CLI- oder -c-Aufrufe
if __name__ == "__main__" or __package__ is None:
    sys.path.append(os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "..")))

def load_runbook_md_section(task_id: str) -> str:
    path = "runbook/runbook_main.md"
    if not os.path.exists(path):
        return f"[RUNBOOK] Fehler: Datei {path} nicht gefunden."

    with open(path, "r", encoding="utf-8") as f:
        content = f.read()

    # Suche nach ###[Leerstelle]M1, M2, ..., V1, V2, ...
    pattern = rf"^###\s+{re.escape(task_id)}\b[^\n]*\n(.*?)(?=^###\s+\w|\Z)"
    match = re.search(pattern, content, re.DOTALL | re.MULTILINE)

    if match:
        return match.group(1).strip()
    else:
        return f"[RUNBOOK] Kein Abschnitt gefunden für {task_id}"
