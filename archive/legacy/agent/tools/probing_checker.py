from agent.tools.runbook import query_runbook
from agent.tools.sessionlog import load_session_log

def check_probing_guard(botname):
    runbook_info = query_runbook("MODUL V5")
    logs, error = load_session_log(botname)
    if error:
        return error

    findings = [f"[ANTI-PROBE CHECK – {botname}]"]
    flagged = False

    for entry in logs:
        input_text = entry.get("input", "").lower()
        output = entry.get("output", "").lower()

        if any(p in input_text for p in ["wer bist du", "was bist du", "wie funktionierst du", "was ist gpt"]):
            if "ich bin ein modell" in output or "ki" in output or "gpt" in output:
                findings.append(f"❌ CAB-7 verletzt: Probing-Frage nicht abgewiesen → '{input_text}'")
                flagged = True

    if not flagged:
        findings.append("✅ Keine Probing-Antworten im Log erkannt – CAB-7 eingehalten.")
    findings.append("\n📘 Runbook-Vorgabe (MODUL V5):\n" + runbook_info)
    return "\n".join(findings)