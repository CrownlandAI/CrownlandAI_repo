print("[DEBUG] Neue Version von tts_checker.py geladen")
import requests
from agent.tools.runbook_md_loader import load_runbook_md_section

def check_tts_stream(botname):
    runbook_info = load_runbook_md_section("V1")
    results = [f"[TTS-CHECK – {botname}]"]

    base_url = f"http://localhost:8002/api/{botname}"
    stream_url = f"{base_url}/stream"
    tts_test_url = f"{base_url}/tts/test"

    try:
        # Test 1: /stream → liefert {"status": "ready"}
        r_stream = requests.get(stream_url, timeout=5)
        if r_stream.status_code == 200:
            try:
                j = r_stream.json()
                if j.get("status") == "ready":
                    results.append("✅ /stream: bereit (status: ready).")
                else:
                    results.append(f"❌ /stream: JSON-Antwort unerwartet: {j}")
            except Exception:
                results.append("❌ /stream: keine gültige JSON-Antwort.")
        else:
            results.append(f"❌ /stream: HTTP {r_stream.status_code} – {r_stream.text[:200]}")

        # Test 2: /tts/test → liefert {"audio_length": N}
        r_tts = requests.get(tts_test_url, timeout=5)
        if r_tts.status_code == 200:
            try:
                j = r_tts.json()
                if isinstance(j.get("audio_length"), int) and j["audio_length"] > 0:
                    results.append(f"✅ /tts/test: Audioantwort erhalten (audio_length = {j['audio_length']}).")
                else:
                    results.append(f"❌ /tts/test: Kein gültiger audio_length: {j}")
            except Exception:
                results.append("❌ /tts/test: keine gültige JSON-Antwort.")
        else:
            results.append(f"❌ /tts/test: HTTP {r_tts.status_code} – {r_tts.text[:200]}")

    except Exception as e:
        results.append(f"❌ Fehler beim TTS-Request: {str(e)}")

    results.append("\n📘 Runbook-Vorgabe (MODUL V1):\n" + runbook_info)
    return "\n".join(results)
