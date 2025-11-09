from pathlib import Path
from agent.constants import PATHS
from agent.tools.runbook_md_loader import load_runbook_md_section

def check_structure(botname: str) -> str:
    runbook_info = load_runbook_md_section("M1")
    findings = [f"[STRUKTUR-CHECK – {botname}]"]

    required_paths = [
        Path(PATHS["bots"]) / botname / "prompts",
        Path(PATHS["embeddings"]) / botname,
        Path(PATHS["frontend"]) / botname,
        Path(PATHS["exports"]) / botname,
        Path(PATHS["sessions"]) / botname,
        Path(PATHS["bots"]) / botname / ".status"
    ]

    for full in required_paths:
        rel = str(full).split(str(Path.cwd()) + "/")[-1]
        if full.exists():
            findings.append(f"✅ vorhanden: {rel}")
        else:
            findings.append(f"❌ fehlt: {rel}")

    findings.append("\n📘 Runbook-Vorgabe (MODUL M1):\n" + runbook_info)
    return "\n".join(findings)
