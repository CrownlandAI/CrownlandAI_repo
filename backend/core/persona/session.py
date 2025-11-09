"""
Thread-safe in-memory session store for persona state.

The original implementation lived in :mod:`backend.core.state`.  Moving it
into the persona package keeps all persona-related concerns colocated.
"""
from __future__ import annotations

from dataclasses import dataclass
from threading import RLock
from typing import Any, Dict, Optional

_SESSIONS: Dict[str, Any] = {}
_SESSION_OVERRIDES: Dict[str, Dict[str, Any]] = {}
_LOCK = RLock()


def sessions_set(session_id: str, info: Any) -> None:
    """Store arbitrary session information keyed by the WebSocket session id."""
    if not session_id:
        return
    with _LOCK:
        _SESSIONS[session_id] = info


def sessions_get(session_id: str) -> Optional[Any]:
    """Return the cached session info or ``None`` when no entry exists."""
    if not session_id:
        return None
    with _LOCK:
        return _SESSIONS.get(session_id)


def sessions_pop(session_id: str) -> None:
    """Remove the session entry together with pending overrides."""
    if not session_id:
        return
    with _LOCK:
        _SESSIONS.pop(session_id, None)
        _SESSION_OVERRIDES.pop(session_id, None)


def session_override_set(session_id: str, **updates: Any) -> None:
    """Store override flags (e.g. forcing text-only responses) for a session."""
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
    """Return a copy of the override flags for the session."""
    if not session_id:
        return {}
    with _LOCK:
        return dict(_SESSION_OVERRIDES.get(session_id, {}))


def session_override_clear(session_id: str) -> None:
    """Clear all overrides for the given session."""
    if not session_id:
        return
    with _LOCK:
        _SESSION_OVERRIDES.pop(session_id, None)


@dataclass
class TurnState:
    """Process-wide fallback turn state for legacy REST flows."""

    speaking: bool = False
    interrupted: bool = False


STATE = TurnState()


def interrupt() -> Dict[str, bool]:
    """
    Mark the legacy turn state as interrupted and stop the speaking flag.

    Returns a JSON-serialisable dict mirroring the previous behaviour of
    :func:`backend.core.state.interrupt`.
    """
    STATE.speaking = False
    STATE.interrupted = True
    return {"stopped": True, "cleared": True}
