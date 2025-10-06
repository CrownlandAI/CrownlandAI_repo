from typing import Dict, Optional, Any
from threading import RLock
from dataclasses import dataclass

# --- Session-Store: generische Session-Infos (thread-safe) --------------------

_SESSIONS: Dict[str, Any] = {}
_SESSION_OVERRIDES: Dict[str, Dict[str, Any]] = {}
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
        _SESSION_OVERRIDES.pop(session_id, None)


def session_override_set(session_id: str, **updates: Any) -> None:
    """Store or clear override flags for a session."""
    if not session_id:
        return
    with _LOCK:
        current = dict(_SESSION_OVERRIDES.get(session_id, {}))
        for key, value in updates.items():
            if value is None:
                current.pop(key, None)
            else:
                current[key] = value
        if current:
            _SESSION_OVERRIDES[session_id] = current
        else:
            _SESSION_OVERRIDES.pop(session_id, None)


def session_override_get(session_id: str) -> Dict[str, Any]:
    """Return a copy of stored overrides for the session."""
    if not session_id:
        return {}
    with _LOCK:
        return dict(_SESSION_OVERRIDES.get(session_id, {}))


def session_override_clear(session_id: str) -> None:
    if not session_id:
        return
    with _LOCK:
        _SESSION_OVERRIDES.pop(session_id, None)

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
