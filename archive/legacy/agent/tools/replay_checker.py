from agent.tools.runbook_md_loader import load_runbook_md_section
from agent.tools.sessionlog import analyze_replay_violations

def check_replay_logic(botname, persona=None):
    runbook_info = load_runbook_md_section("V3")
    log_analysis = analyze_replay_violations(botname)

    report = f"[REPLAY-PRÜFUNG: {botname} / Persona: {persona}]"
    report += "\n\n📘 Runbook-Vorgabe (MODUL V3):\n" + runbook_info
    report += "\n\n🧾 Sessionlog-Auswertung:\n" + log_analysis
    report += "\n\n✅ Erwartung laut CAB: Replay = identische Eingabe, andere Persona, stilistische Variation, keine Neutralität, kein GPT-Stil."
    return report
