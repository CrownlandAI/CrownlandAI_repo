import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))

from legacy.agent.gpt_agent import CrownlandAgent
from legacy.scripts.context_loader import load_context
import json

def init_agent(botname="thevoice", context_path="legacy/agent/agent_context.yaml"):
    ctx = load_context(context_path)
    agent = CrownlandAgent(botname=botname)
    return agent

def run_full_analysis(botname="thevoice"):
    agent = init_agent(botname)
    results = agent.run_full_deployment()
    print("\n🧭 Crownland Systembild für Bot:", botname)
    for idx, result in enumerate(results):
        print(f"\n--- Modul {{idx + 1}} ---")
        gpt = result.get("gpt_feedback", {})
        print("✅ GPT Feedback:")
        print(gpt.get("text", "– Kein Text –"))
        if gpt.get("python_code"):
            print("⚙️ Vorschlag (Code):")
            print(gpt["python_code"])
        if gpt.get("data"):
            print("📊 Daten:")
            print(json.dumps(gpt["data"], indent=2, ensure_ascii=False))
    print("\n✅ Systemanalyse abgeschlossen.")

# Automatischer Aufruf beim Start
if __name__ == "__main__":
    run_full_analysis()
