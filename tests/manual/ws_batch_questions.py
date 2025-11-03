# tests/manual/ws_batch_questions.py
# Batch-Test für The Voice – Round-Robin Personas, Text-Only-kompatibel,
# robuste WS-Fehlerbehandlung, KEIN Truncation der Antworten in der Batch-Datei.

import asyncio
import json
import websockets
import requests
from websockets.exceptions import ConnectionClosed, ConnectionClosedError, ConnectionClosedOK
from asyncio import IncompleteReadError
from pathlib import Path
from datetime import datetime

from backend.core.paths import BATCH_RESULTS_ROOT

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
OUTPUT_DIR = BATCH_RESULTS_ROOT / "ws_tests"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_FILE = OUTPUT_DIR / f"batch_results_{ts}.txt"

def now_local_str() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S %Z")


async def run_one(idx: int, question: str, persona: str) -> tuple[int, str, str, str]:
    """
    Rückgabe: (index, question, answer_marker, persona_used)
    answer_marker: z.B. "[response:Altman] <VOLLER TEXT>" oder "[SunArticle:Sun] <HEADLINE>\n<BODY>"
    """
    ws = None
    try:
        ws = await websockets.connect(URI, ping_interval=None)

        # 1) READY vom Server -> echten sid nutzen
        try:
            ready_raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
            ready = json.loads(ready_raw)
            if ready.get("type") != "ready":
                return idx, question, f"[unexpected ready:{persona}] {ready}", persona
            server_sid = ready.get("sid", "n/a")
        except (ConnectionClosed, ConnectionClosedError, ConnectionClosedOK) as e:
            return idx, question, f"[closed:{persona}] code={getattr(e, 'code', 'n/a')} reason={getattr(e, 'reason', '')}", persona
        except IncompleteReadError:
            return idx, question, f"[closed:{persona}] incomplete-read", persona
        except Exception as e:
            return idx, question, f"[ready-timeout/error:{persona}] {e}", persona

        # 2) Persona für diese Session setzen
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

        # 3) Frage senden
        try:
            await ws.send(question)
        except (ConnectionClosed, ConnectionClosedError, ConnectionClosedOK) as e:
            return idx, question, f"[closed:{persona}] code={getattr(e, 'code', 'n/a')} reason={getattr(e, 'reason', '')}", persona

        # 4) Antwort lesen (bis Audio / Sun-Artikel / Text / Diagnose)
        end_by = asyncio.get_event_loop().time() + 12.0
        while True:
            remaining = end_by - asyncio.get_event_loop().time()
            if remaining <= 0:
                return idx, question, f"[timeout:{persona}]", persona

            try:
                frame = await asyncio.wait_for(ws.recv(), timeout=remaining)
            except (ConnectionClosed, ConnectionClosedError, ConnectionClosedOK) as e:
                return idx, question, f"[closed:{persona}] code={getattr(e, 'code', 'n/a')} reason={getattr(e, 'reason', '')}", persona
            except IncompleteReadError:
                return idx, question, f"[closed:{persona}] incomplete-read", persona
            except Exception as e:
                return idx, question, f"[error:{persona}] {e}", persona

            # Audio-Bytes?
            if isinstance(frame, (bytes, bytearray)):
                return idx, question, f"[audio:{persona}] {len(frame)} bytes", persona

            # JSON?
            try:
                j = json.loads(frame)
            except Exception:
                # Fallback: unparsebares Text-Frame → vollständig zurückgeben
                return idx, question, f"[text:{persona}] {frame}", persona

            t = j.get("type")
            if t == "interrupt":
                continue
            if t == "diagnostic":
                return idx, question, f"[diag:{persona}] {j.get('stage')}:{j.get('detail')}", persona

            # Sun-Artikel vollständig (Headline + Body)
            if all(k in j for k in ("headline", "subheadline", "body")):
                headline = j.get("headline", "")
                body = j.get("body", "")
                marker = f"[SunArticle:{persona}] {headline}\n{body}"
                return idx, question, marker, persona

            # Voice-Text vollständig
            if "text" in j:  # {"type":"response_text","persona":..., "text":"<VOLLER TEXT>"}
                full_text = j.get("text", "")
                marker = f"[response:{persona}] {full_text}"
                return idx, question, marker, persona

            # Generische JSON-Antwort (falls später nötig)
            if "response" in j:
                return idx, question, f"[response:{persona}] {j['response']}", persona


    finally:
        try:
            if ws and ws.open:
                await ws.close(code=1000, reason="ok")
        except Exception:
            pass
        await asyncio.sleep(0.05)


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
        persona = PERSONAS[(i - 1) % len(PERSONAS)]
        res = await run_one(i, q, persona)
        results.append(res)
        # Sofort in Datei schreiben – ohne Kürzung
        idx, qq, ans, persona_used = res
        with open(OUTPUT_FILE, "a", encoding="utf-8") as out:
            out.write(f"[{now_local_str()}] Q{idx} ({persona_used}): {qq}\n")
            out.write(f"[{now_local_str()}] A{idx}: {ans}\n\n")
        await asyncio.sleep(0.1)

    # Zusammenfassung
    summary = {}
    for _, _, ans, _ in results:
        key = ans.split()[0] if ans else "unknown"
        summary[key] = summary.get(key, 0) + 1
    print("SUMMARY:", summary)
    print(f"Batch results written to {OUTPUT_FILE}")


if __name__ == "__main__":
    asyncio.run(main())
