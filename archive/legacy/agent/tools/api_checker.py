import requests
from agent.tools.runbook_md_loader import load_runbook_md_section

def check_api(botname):
    runbook_info = load_runbook_md_section("M2")
    results = [f"[API-CHECK – {botname}]"]

    url = f"http://localhost:8002/api/{botname}/health"
    try:
        response = requests.get(url, timeout=3)
        if response.status_code == 200 and response.json().get("status") == "ok":
            results.append('✅ API erreichbar: /health liefert {"status":"ok"}')
        else:
            results.append(f"❌ Unerwartete API-Antwort: {response.status_code} – {response.text}")
    except Exception as e:
        results.append(f"❌ API-Fehler: {str(e)}")

    results.append("\n📘 Runbook-Vorgabe (MODUL M2):\n" + runbook_info)
    return "\n".join(results)

