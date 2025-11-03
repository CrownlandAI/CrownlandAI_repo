import os
import json
from pathlib import Path

from backend.core.paths import SESSIONS_ROOT

DEFAULT_LOG_DIR = SESSIONS_ROOT / "thevoice"
LOG_DIR = str(Path(os.getenv("SESSION_ANALYSIS_DIR", DEFAULT_LOG_DIR)).expanduser())

def load_logs():
    """Lädt alle .jsonl-Session-Logs aus dem Log-Verzeichnis."""
    for fname in sorted(os.listdir(LOG_DIR)):
        if not fname.endswith(".jsonl"):
            continue
        sid = fname.replace(".jsonl", "")
        path = os.path.join(LOG_DIR, fname)
        with open(path, "r", encoding="utf-8") as f:
            events = [json.loads(line) for line in f]
        yield sid, events

def analyse_logs():
    for sid, events in load_logs():
        print("="*80)
        print(f"Session: {sid}")
        for ev in events:
            etype = ev.get("type")
            if etype == "user_prompt":
                print(f"\n[Prompt] ({ev.get('source','?')}): {ev.get('prompt')}")
            elif etype == "retrieved_chunks":
                chunks = ev.get("chunks", [])
                print(f"[Retrieved Chunks] ({len(chunks)})")
                for i, c in enumerate(chunks, 1):
                    # c ist typischerweise ein String oder Dict mit "text"
                    if isinstance(c, dict):
                        txt = c.get("text") or json.dumps(c, ensure_ascii=False)
                    else:
                        txt = str(c)
                    snippet = txt if len(txt) < 200 else txt[:200] + "..."
                    print(f"  {i:02d}: {snippet}")
            elif etype == "bot_response" and ev.get("content_type") == "text":
                resp = ev.get("response", {})
                if isinstance(resp, dict):
                    text = resp.get("text") or json.dumps(resp, ensure_ascii=False)
                else:
                    text = str(resp)
                print(f"\n[Response] ({ev.get('source','?')}):\n{text}\n")
            elif etype == "bot_response" and ev.get("content_type") == "audio":
                print(f"[Audio Response] {ev.get('bytes')} bytes (skipped)")

if __name__ == "__main__":
    analyse_logs()
