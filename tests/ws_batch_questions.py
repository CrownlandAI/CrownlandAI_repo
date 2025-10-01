import asyncio
import json
import websockets
import requests
from pathlib import Path
from datetime import datetime

# Pfade
ROOT = Path(__file__).resolve().parents[1]
QUESTIONS_FILE = ROOT / "test_questions.txt"

# Ziel-WS-URI (lokal, ohne NGINX)
URI = "ws://127.0.0.1:8002/api/thevoice/ws/dialog"
BOTNAME = "thevoice"

# Personas – Round Robin Reihenfolge
PERSONAS = ["Altman", "Anand", "Young", "Sun"]

# Ausgabedatei mit Zeitstempel
ts = datetime.now().strftime("%Y%m%d_%H%M%S")
OUTPUT_FILE = ROOT / f"batch_results_{ts}.txt"

def now_local_str() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")

async def run_one(idx: int, question: str, persona: str) -> tuple[int, str, str, str]:
    """
    Rückgabe: (index, question, answer_marker, persona_used)
    """
    async with websockets.connect(URI, ping_interval=None) as ws:
        # READY vom Server -> echten sid nutzen
        ready_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
        ready = json.loads(ready_raw)
        if ready.get("type") != "ready":
            return idx, question, f"[unexpected ready] {ready}", "n/a"
        server_sid = ready.get("sid", "n/a")

        # Persona für diese Session setzen
        try:
            r = requests.post(
                f"http://127.0.0.1:8002/api/{BOTNAME}/persona",
                headers={"Content-Type": "application/json", "X-Session-ID": server_sid},
                json={"persona": persona},
                timeout=3
            )
            if r.status_code != 200:
                return idx, question, f"[persona failed:{persona}] {r.text}", persona
        except Exception as e:
            return idx, question, f"[persona error:{persona}] {e}", persona

        # Frage senden
        await ws.send(question)

        # Antwortfenster 12 Sekunden
        end_by = asyncio.get_event_loop().time() + 12.0
        while True:
            remaining = end_by - asyncio.get_event_loop().time()
            if remaining <= 0:
                return idx, question, f"[timeout:{persona}]", persona

            frame = await asyncio.wait_for(ws.recv(), timeout=remaining)

            if isinstance(frame, (bytes, bytearray)):
                return idx, question, f"[audio:{persona}] {len(frame)} bytes", persona

            try:
                j = json.loads(frame)
            except Exception:
                return idx, question, f"[text:{persona}] {str(frame)[:200]}", persona

            t = j.get("type")
            if t == "interrupt":
                continue
            if t == "diagnostic":
                return idx, question, f"[diag:{persona}] {j.get('stage')}:{j.get('detail')}", persona
            if all(k in j for k in ("headline", "subheadline", "body")):
                return idx, question, f"[SunArticle:{persona}] {j.get('headline','')[:120]}", persona
            if "text" in j or "response" in j:
                return idx, question, f"[response:{persona}] {str(j)[:200]}", persona

async def main():
    if not QUESTIONS_FILE.is_file():
        print(f"Questions file not found: {QUESTIONS_FILE}")
        return

    questions = [line.strip() for line in QUESTIONS_FILE.read_text(encoding="utf-8").splitlines() if line.strip()]

    results = []
    # Datei-Header
    with open(OUTPUT_FILE, "w", encoding="utf-8") as out:
        out.write(f"# Batch run at {now_local_str()}\n\n")

    for i, q in enumerate(questions, 1):
        # Persona Round Robin auswählen
        persona = PERSONAS[(i - 1) % len(PERSONAS)]
        idx, qq, ans, persona_used = await run_one(i, q, persona)
        results.append((idx, qq, ans, persona_used))
        # Sofort in Datei schreiben
        with open(OUTPUT_FILE, "a", encoding="utf-8") as out:
            out.write(f"[{now_local_str()}] Q{idx} ({persona_used}): {qq}\n")
            out.write(f"[{now_local_str()}] A{idx}: {ans}\n\n")
        await asyncio.sleep(0.1)

    summary = {}
    for _, _, ans, _ in results:
        key = ans.split()[0] if ans else "unknown"
        summary[key] = summary.get(key, 0) + 1
    print("SUMMARY:", summary)
    print(f"Batch results written to {OUTPUT_FILE}")

if __name__ == "__main__":
    asyncio.run(main())
