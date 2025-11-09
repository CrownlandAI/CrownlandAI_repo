import os
import sys
from pathlib import Path

import requests
from dotenv import load_dotenv

ROOT_DIR = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT_DIR))

from backend.core.env import get_env

load_dotenv(ROOT_DIR / "config/.env")

API_KEY = get_env("ELEVENLABS_API_KEY")
VOICE_ID = os.getenv("GREETER_VOICE_ID") or os.getenv("VOICE_NEUTRAL")
BOT_NAME = "thevoice"

if not API_KEY or not VOICE_ID:
    raise RuntimeError("Missing ELEVENLABS_API_KEY or GREETER_VOICE_ID/VOICE_NEUTRAL in environment (env variable or *_FILE secret)")


TARGET_DIR = f"/data/preloads/{BOT_NAME}"
os.makedirs(TARGET_DIR, exist_ok=True)

headers = {
    "xi-api-key": API_KEY,
    "Content-Type": "application/json",
    "Accept": "audio/mpeg"
}

text_prompts = {
    "welcome_perspectives_opening_01.mp3": "Welcome to Crownland AI. Here, you can explore its logic and vision through different public perspectives – each offering a unique way of seeing the system.",
    "welcome_choose_lens_02.mp3": "This is Crownland AI. When you're ready, choose the lens through which you’d like to understand its structure, ethics, and purpose.",
    "welcome_inquiry_invite_03.mp3": "Welcome. Crownland AI invites you to ask questions – and decide which kind of perspective you’d like to hear from.",
    "welcome_modes_of_thinking_04.mp3": "You've just opened Crownland AI. To explore it fully, you can frame your inquiry through different modes of thinking – from technical to civic, institutional to journalistic.",
    "welcome_narrative_or_logic_05.mp3": "Hello and welcome. This space lets you explore Crownland AI’s foundations – and choose how it’s explained: through law, logic, narrative, or consequence.",
    "welcome_choose_response_style_06.mp3": "This is Crownland AI. You'll soon be able to ask your own questions – and select the kind of response style that resonates most with you.",
    "welcome_multiple_voices_07.mp3": "Welcome. Rather than offering a single voice, Crownland AI responds from different public perspectives – so you can navigate the system your way.",
    "welcome_own_discovery_08.mp3": "You’ve entered Crownland AI. It’s more than one story – you decide which viewpoint guides your discovery.",
    "welcome_reference_points_09.mp3": "This is not a standard introduction. Here, Crownland AI can respond from multiple reference points – reflecting the way diverse people make sense of systems.",
    "welcome_lens_selector_10.mp3": "Welcome. Think of this as a public lens selector. Each perspective helps reveal a different side of Crownland AI’s design.",
    "welcome_angles_of_logic_11.mp3": "Thanks for stopping by. Crownland AI lets you explore its logic from several angles – legal, technical, social, or editorial – depending on what you ask.",
    "welcome_choose_frame_12.mp3": "Hello. Before diving in, you’ll be able to choose the perspective that fits your way of thinking – and have your questions answered through that frame."
}

for filename, text in text_prompts.items():
    path = os.path.join(TARGET_DIR, filename)

    payload = {
        "text": text,
        "model_id": "eleven_monolingual_v1",
        "voice_settings": {
            "stability": 0.75,
            "similarity_boost": 0.75
        }
    }

    print(f"[→] Generating: {filename}")
    response = requests.post(
        f"https://api.elevenlabs.io/v1/text-to-speech/{VOICE_ID}",
        json=payload,
        headers=headers,
        timeout=15
    )

    if response.status_code == 200 and response.content and len(response.content) > 2000:
        with open(path, "wb") as f:
            f.write(response.content)
        print(f"[✔] Saved: {path}")
    else:
        print(f"[✖] Error for {filename}: {response.status_code} - {response.text[:100]}")
