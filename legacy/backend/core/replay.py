from __future__ import annotations
from pathlib import Path
from datetime import datetime
from typing import Optional, Dict
import json
import logging

from backend.core.persona_manager import get_active_persona
from backend.core.paths import SESSIONS_ROOT

logger = logging.getLogger("crownland.replay")

# Log-Ziel
# Legacy daily log location; retained only for historical compatibility
LOG_DIR = (SESSIONS_ROOT / "legacy" / "thevoice").resolve()
LOG_DIR.mkdir(parents=True, exist_ok=True)

# Pro-Session-Store (statt global): { sid: {"last_input": str|None, "last_persona": str|None} }
_session_state: Dict[str, Dict[str, Optional[str]]] = {}

def _state_for(session_id: Optional[str]) -> Dict[str, Optional[str]]:
    key = session_id or "_default"
    if key not in _session_state:
        _session_state[key] = {"last_input": None, "last_persona": None}
    return _session_state[key]

def store_prompt(text: str, session_id: Optional[str] = None, persona: Optional[str] = None) -> Path:
    """
    Speichert Eingabetext + (falls vorhanden) Persona pro Session als JSONL
    und aktualisiert den pro-Session State.
    - Persona-Priorität: expliziter Parameter > aktive Persona aus Session > None
    """
    # Persona aus Session holen, falls nicht explizit übergeben
    persona_name: Optional[str] = persona
    if persona_name is None and session_id:
        try:
            persona_name = get_active_persona(session_id).name
        except Exception:
            persona_name = None

    item = {
        "ts": datetime.utcnow().isoformat() + "Z",
        "session_id": session_id,
        "persona": persona_name,
        "text": text or "",
    }

    # JSONL-Append (tagesbasiert)
    fn = LOG_DIR / f"{datetime.utcnow().strftime('%Y%m%d')}.jsonl"
    with open(fn, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(item, ensure_ascii=False) + "\n")

    # Pro-Session State aktualisieren
    st = _state_for(session_id)
    st["last_input"] = item["text"]
    st["last_persona"] = persona_name

    return fn

def replay_to(new_persona: str, session_id: Optional[str] = None) -> Optional[str]:
    """
    Liefert die letzte Frage der Session für eine erneute Antwort mit anderer Persona.
    Aktualisiert die gemerkte Persona auf new_persona.
    """
    st = _state_for(session_id)
    question = st.get("last_input")
    previous = st.get("last_persona")

    if not question or not previous:
        logger.warning("[REPLAY] No previous input or persona found (sid=%s).", session_id or "_default")
        return None

    st["last_persona"] = new_persona
    logger.info("[REPLAY sid=%s] %s → %s: %s", session_id or "_default", previous, new_persona, question)

    return question
