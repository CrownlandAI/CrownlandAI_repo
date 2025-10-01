from pathlib import Path
from typing import Optional, List
import logging
import random

# Vereinheitlichte Pfade via pathlib
ROOT = Path("/home/ubuntu/CrownlandAI_new")
FALLBACKS = ROOT / "data" / "fallbacks"

logger = logging.getLogger("crownland.fallback")


def _read_bytes(p: Path) -> Optional[bytes]:
    try:
        with open(p, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None
    except Exception as e:
        logger.warning("[FALLBACK] Fehler beim Lesen %s: %s", p, e)
        return None


def load_fallback(persona: str) -> Optional[bytes]:
    """
    Gibt das Fallback-Audio (MP3) für die angegebene Persona zurück.
    Priorität:
      1) {persona}_offline.mp3
      2) {persona}_fallback.mp3
      3) zufällige Datei mit Persona-Substring (*.mp3)
      4) neutral_offline.mp3 / neutral_fallback.mp3
    Gibt None zurück, wenn nichts gefunden wurde.
    """
    name = (persona or "").strip().lower()

    # 1) Exakte Kandidaten bevorzugen (neu + alt)
    candidates: List[Path] = [
        FALLBACKS / f"{name}_offline.mp3",
        FALLBACKS / f"{name}_fallback.mp3",
    ]
    for c in candidates:
        b = _read_bytes(c)
        if b:
            logger.info("[FALLBACK] ▶ Using %s", c.name)
            return b

    # 2) 🎲 Zufällige Auswahl aus Persona-Matches
    if FALLBACKS.is_dir():
        try:
            matches = [p for p in FALLBACKS.glob("*.mp3") if name in p.stem.lower()]
            if matches:
                chosen = random.choice(matches)
                logger.info("[FALLBACK] ▶ Random: %s", chosen.name)
                b = _read_bytes(chosen)
                if b:
                    return b
        except Exception as e:
            logger.warning("[FALLBACK] Fehler beim Random-Scan: %s", e)

    # 3) Neutrale Defaults (neu + alt)
    for neutral in ("neutral_offline.mp3", "neutral_fallback.mp3"):
        b = _read_bytes(FALLBACKS / neutral)
        if b:
            logger.warning("[FALLBACK] ⚠ Using default fallback: %s", neutral)
            return b

    logger.warning("[FALLBACK] ❌ Keine Fallback-Datei gefunden (persona=%s)", name)
    return None
