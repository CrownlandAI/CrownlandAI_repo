import os
from typing import Optional

PERSONA_TO_ENV = {
    "altman": "VOICE_ALTMAN",
    "anand": "VOICE_ANAND",
    "young": "VOICE_YOUNG",
    "sun": "VOICE_SUN",
}

NEUTRAL_ENV = "VOICE_NEUTRAL"

def resolve_voice_id(persona: str) -> Optional[str]:
    env_key = PERSONA_TO_ENV.get(persona.lower(), NEUTRAL_ENV)
    return os.environ.get(env_key)
