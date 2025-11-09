#!/usr/bin/env python3

import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT_DIR))

from backend.core.env import get_env

# ⚠️ Voraussetzung: .env muss korrekt sein (ELEVENLABS_API_KEY + VOICE_* Variablen)
load_dotenv(ROOT_DIR / "config/.env")

ELEVEN_API = "https://api.elevenlabs.io/v1/text-to-speech"
FALLBACK_DIR = ROOT_DIR / "data/fallbacks"

fallback_messages = {
    "altman": "The signal just dropped — one of those humbling reminders that progress is never linear.",
    "anand": "Connection paused. Transparency demands I admit it: we’ll resume in a moment.",
    "young": "Looks like we hit a little static — think of it as a pause before the next idea.",
    "sun": "Line’s down for now. Straightforward truth: we’ll pick it up again shortly."
}

# 🔒 Existenz und Schreibbarkeit prüfen
if not FALLBACK_DIR.is_dir():
    raise RuntimeError(f"Missing fallback directory: {FALLBACK_DIR}")

api_key = get_env("ELEVENLABS_API_KEY")
if not api_key:
    raise RuntimeError("ELEVENLABS_API_KEY not configured (env variable or *_FILE secret)")

headers = {
    "xi-api-key": api_key,
    "Content-Type": "application/json",
    "Accept": "audio/mpeg"
}

for persona, text in fallback_messages.items():
    voice_var = f"VOICE_{persona.upper()}"
    voice_id = os.getenv(voice_var)

    if not voice_id:
        print(f"[⚠] {voice_var} missing in ENV – skipping {persona}")
        continue

    payload = {
        "text": text,
        "model_id": "eleven_monolingual_v1",
        "voice_settings": {
            "stability": 0.5,
            "similarity_boost": 0.75
        }
    }

    url = f"{ELEVEN_API}/{voice_id}"
    try:
        print(f"[→] Requesting TTS for {persona}...")
        response = requests.post(url, headers=headers, json=payload, timeout=10)

        if response.status_code != 200:
            print(f"[✖] {persona} → TTS API error {response.status_code}: {response.text[:100]}")
            continue

        if not response.content or len(response.content) < 200:
            print(f"[✖] {persona} → TTS returned invalid or empty content")
            continue

        target_path = FALLBACK_DIR / f"{persona}_offline.mp3"
        with target_path.open("wb") as f:
            f.write(response.content)

        print(f"[✔] {persona}_offline.mp3 saved ({len(response.content)} bytes)")

    except Exception as e:
        print(f"[‼] {persona} → Exception: {e}")
