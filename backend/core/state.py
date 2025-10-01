from typing import Dict, Optional, Any
from threading import RLock
from dataclasses import dataclass

# --- Session-Store: generische Session-Infos (thread-safe) --------------------

_SESSIONS: Dict[str, Any] = {}
_LOCK = RLock()

def sessions_set(session_id: str, info: Any) -> None:
    """Speichert beliebige Session-Info unter einer Session-ID."""
    with _LOCK:
        _SESSIONS[session_id] = info

def sessions_get(session_id: str) -> Optional[Any]:
    """Gibt Session-Info für Session-ID zurück oder None."""
    with _LOCK:
        return _SESSIONS.get(session_id)

def sessions_pop(session_id: str) -> None:
    """Entfernt Session-ID aus dem Store."""
    with _LOCK:
        _SESSIONS.pop(session_id, None)

# --- Bestehender Turn-State (Backwards-Compat) --------------------------------

@dataclass
class TurnState:
    speaking: bool = False
    interrupted: bool = False

STATE = TurnState()

def interrupt():
    STATE.speaking = False
    STATE.interrupted = True
    return {"stopped": True, "cleared": True}
