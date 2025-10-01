import os
import json
from datetime import datetime

# CAB-verbindlicher Pfad für Sessionlogs
SESSION_DIR = "/data/sessions/thevoice"

def ensure_log_dir():
    if not os.path.isdir(SESSION_DIR):
        os.makedirs(SESSION_DIR, exist_ok=True)

def log_turn(session_id: str, input_text: str, persona: str, fallback_used: bool, audio_bytes: bytes, replay_info: dict = None):
    ensure_log_dir()

    entry = {
        "timestamp": datetime.utcnow().isoformat(),
        "input": input_text,
        "persona": persona,
        "fallback": fallback_used,
        "audio_size": len(audio_bytes) if audio_bytes else 0
    }

    if replay_info:
        entry.update(replay_info)

    logpath = os.path.join(SESSION_DIR, f"{session_id}.jsonl")
    with open(logpath, "a") as logfile:
        logfile.write(json.dumps(entry) + "\n")
