import os
import sys
import yaml
import json

sys.path.append(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from agent.gpt_agent import CrownlandAgent
from agent.tools.validate_system_state import run_system_validation
from agent.tools.model_checker import check_model_consistency

SYSTEM_MAP_PATH = "/opt/crownland_env/system_map.yaml"

if not os.path.exists(SYSTEM_MAP_PATH):
    print(f"[FATAL] system_map.yaml nicht gefunden unter {SYSTEM_MAP_PATH}")
    sys.exit(1)

try:
    with open(SYSTEM_MAP_PATH, "r") as f:
        SYSTEM_MAP = yaml.safe_load(f)
        if not isinstance(SYSTEM_MAP, dict):
            raise ValueError("system_map.yaml enthält kein gültiges YAML-Dokument")
except Exception as e:
    print(f"[FATAL] Fehler beim Laden von system_map.yaml: {str(e)}")
    sys.exit(1)

def main():
    print("[INFO] Starte Systemvalidierung gemäß system_map.yaml …")
    validation_report = run_system_validation(SYSTEM_MAP)

    print("\n[VALIDATION RESULT]")
    for group, items in validation_report.items():
        print(f"\n--- {group.upper()} ---")
        for item in items:
            print(item)

    print("\n[INFO] Starte CrownlandAgent …")
    agent = CrownlandAgent(botname="thevoice", system_map=SYSTEM_MAP)
    report = agent.run_full_deployment()

    # Zusätzlich: Modellkonsistenz prüfen
    model_check = check_model_consistency()
    report.append(model_check)

    print("\n[AGENT REPORT]")
    for idx, entry in enumerate(report):
        task_id = entry.get("module", f"Task-{idx+1}")
        print(f"\n[{task_id}]")
        print("\n📦 Result:")
        print(entry.get("result", entry))
        print("\n📘 GPT-Feedback:")
        print(entry.get("gpt_feedback", {}))
        print("\n" + "-" * 60)

if __name__ == "__main__":
    main()



