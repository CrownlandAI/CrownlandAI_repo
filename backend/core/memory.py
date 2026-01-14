from __future__ import annotations

from typing import Optional, Dict, Any

# Unified: delegate to scripts.log_session (Phase 1)
def log_turn(
    session_id: str,
    input_text: str,
    persona: str,
    fallback_used: bool,
    audio_bytes: Optional[bytes],
    replay_info: Optional[Dict[str, Any]] = None,
    user_id: Optional[str] = None,
    bot: Optional[str] = None,
) -> None:
    try:
        from scripts import log_session
        bot_name = bot or getattr(log_session, "BOT_NAME", "thevoice")
        payload: Dict[str, Any] = {
            "name": "turn_summary",
            "input": input_text,
            "persona": persona,
            "fallback": bool(fallback_used),
            "audio_size": int(len(audio_bytes) if audio_bytes else 0),
        }
        if replay_info and isinstance(replay_info, dict):
            payload.update(replay_info)
        if user_id:
            payload["django_user_id"] = user_id
        log_session.log_event(bot_name, session_id, payload)
    except Exception:
        # best-effort; never break the main path
        return
