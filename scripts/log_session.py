# scripts/log_session.py
# Einheitliches JSONL-Logging für The Voice (fragen/antworten/ereignisse)
# - Keine Kürzung, vollständige Payloads
# - Optionaler User-Bezug über user_id (keine Passwörter!)

from __future__ import annotations
import os
import json
import time
from pathlib import Path
from typing import Any, Dict, Optional

BOT_NAME = "thevoice"
SESS_DIR = Path("data") / "sessions" / BOT_NAME
SESS_DIR.mkdir(parents=True, exist_ok=True)


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime())


def _path_for_session(session_id: str) -> Path:
    # Pro Session eine JSONL-Datei (anhängend)
    safe = "".join(ch for ch in session_id if ch.isalnum() or ch in ("-", "_"))
    return SESS_DIR / f"{safe}.jsonl"


def _write(session_id: str, record: Dict[str, Any]) -> None:
    p = _path_for_session(session_id)
    with p.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


def log_user_prompt(bot: str, session_id: str, text: str, *, source: str = "voice", user_id: Optional[str] = None) -> None:
    rec = {
        "ts": _now_iso(),
        "type": "user_prompt",
        "bot": bot,
        "session_id": session_id,
        "source": source,
        "user_id": user_id,
        "text": text,
    }
    _write(session_id, rec)


def log_bot_response(bot: str, session_id: str, payload: Any, *, source: str = "text", user_id: Optional[str] = None) -> None:
    """
    payload ist ein JSON-fähiges Objekt:
      - für Voice-Personas (TEXT_ONLY=true): {"type":"response_text","persona":..., "text": "..."}
      - für Sun: {"headline": "...", "subheadline": "...", "body": "..."}
    """
    rec = {
        "ts": _now_iso(),
        "type": "bot_response",
        "bot": bot,
        "session_id": session_id,
        "source": source,
        "user_id": user_id,
        "payload": payload,   # Vollständige Struktur, keine Kürzung
    }
    _write(session_id, rec)


def log_event(bot: str, session_id: str, payload: Dict[str, Any]) -> None:
    """
    Freies Ereignis-Logging (z. B. retrieved_chunks, Diagnostik, Audio-Fallback).
    """
    rec = {
        "ts": _now_iso(),
        "type": "event",
        "bot": bot,
        "session_id": session_id,
        "payload": payload,   # frei strukturiert
    }
    _write(session_id, rec)
