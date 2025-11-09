import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT_DIR))

from backend.core.env import get_env

load_dotenv(ROOT_DIR / "config/.env")

text = "Crownland AI is currently offline. Unlike other systems, it knows when not to talk."
voice_id = os.getenv("VOICE_NEUTRAL")
api_key = get_env("ELEVENLABS_API_KEY")

if not voice_id or not api_key:
    raise RuntimeError("VOICE_NEUTRAL or ELEVENLABS_API_KEY missing (env variable or *_FILE secret)")

url = f"https://api.elevenlabs.io/v1/text-to-speech/{voice_id}"
headers = {
    "xi-api-key": api_key,
    "Content-Type": "application/json",
    "Accept": "audio/mpeg"
}
payload = {
    "text": text,
    "model_id": "eleven_monolingual_v1",
    "voice_settings": {
        "stability": 0.5,
        "similarity_boost": 0.75
    }
}

print("[→] Requesting fallback audio for NEUTRAL...")
response = requests.post(url, headers=headers, json=payload)

if response.status_code != 200:
    print("[✖] TTS API error:", response.status_code, response.text)
    exit(1)

target_path = "/data/fallbacks/neutral_offline.mp3"
with open(target_path, "wb") as f:
    f.write(response.content)

print(f"[✔] neutral_offline.mp3 saved to {target_path} ({len(response.content)} bytes)")
