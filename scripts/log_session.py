import os
import json
from datetime import datetime
from typing import Optional
from fastapi import Request

# --- Logging-Verzeichnis-Setup --------------------------------------

def ensure_log_dir(botname: str) -> str:
    path = os.path.join("data", "sessions", botname)
    os.makedirs(path, exist_ok=True)
    return path

def get_log_path(botname: str, session_id: str) -> str:
    log_dir = ensure_log_dir(botname)
    filename = f"{session_id}.jsonl"
    return os.path.join(log_dir, filename)

# --- Zentrale Log-Funktion ------------------------------------------

def log_event(botname: str, session_id: str, event_data: dict, django_user_id: Optional[int] = None):
    """
    Schreibt ein Event ins Session-Log.
    Fällt bei Fehlern auf Fallback-Datei zurück.
    """
    log_path = get_log_path(botname, session_id)
    try:
        with open(log_path, "a", encoding="utf-8") as f:
            json.dump(event_data, f, ensure_ascii=False)
            f.write("\n")
    except Exception:
        fallback = f"log_fallback_{datetime.now().isoformat()}.jsonl"
        with open(fallback, "a", encoding="utf-8") as f:
            json.dump({
                "event": "logging_failure",
                "recovered": False,
                "data": event_data
            }, f, ensure_ascii=False)
            f.write("\n")

    # Best-effort: also persist into Django admin if available
    try:
        from server.crownland_site.telemetry.django_bridge import log_event_to_django
        # Pass through persona if present
        persona = event_data.get("persona", "") if isinstance(event_data, dict) else ""
        if django_user_id is not None:
            event_data = dict(event_data)
            event_data["django_user_id"] = int(django_user_id)
        log_event_to_django(botname, session_id, event_data, persona=persona)
    except Exception:
        # Silently ignore ORM/import errors
        pass

# --- High-Level-API für WS/HTTP-Hooks -------------------------------

def log_user_prompt(botname: str, session_id: str, prompt: str, source: str = "text", persona: Optional[str] = None, django_user_id: Optional[int] = None):
    """
    Quelle 'text' = Tests / Skripte
    Quelle 'voice' = UI/Browser (ASR / V2V)
    """
    payload = {
        "timestamp": datetime.utcnow().isoformat(),
        "type": "user_prompt",
        "source": source,
        "prompt": prompt,
    }
    if persona:
        payload["persona"] = persona
    log_event(botname, session_id, payload, django_user_id=django_user_id)

def log_bot_response(botname: str, session_id: str, response, source: str = "text", persona: Optional[str] = None, django_user_id: Optional[int] = None):
    """
    Loggt Bot-Antworten. Audio wird übersprungen.
    """
    if isinstance(response, (bytes, bytearray)):
        # nur Metainformation loggen, kein Audio dumpen
        payload = {
            "timestamp": datetime.utcnow().isoformat(),
            "type": "bot_response",
            "source": source,
            "content_type": "audio",
            "bytes": len(response)
        }
        if persona:
            payload["persona"] = persona
        log_event(botname, session_id, payload, django_user_id=django_user_id)
        return

    # Erwartet Text oder JSON
    try:
        parsed = response if isinstance(response, dict) else {"text": str(response)}
    except Exception:
        parsed = {"raw": str(response)}

    payload = {
        "timestamp": datetime.utcnow().isoformat(),
        "type": "bot_response",
        "source": source,
        "content_type": "text",
        "response": parsed
    }
    if persona:
        payload["persona"] = persona
    log_event(botname, session_id, payload, django_user_id=django_user_id)

# --- Optional: Helper, um Session-ID aus Request zu ziehen -----------

def extract_session_id(request: Request) -> str:
    """
    Holt die Session-ID aus WS/HTTP-Requests.
    Unterstützt Query-Parameter (?sid=...) und Header X-Session-ID.
    """
    sid = request.query_params.get("sid")
    if not sid:
        sid = request.headers.get("X-Session-ID", "unknown")
    return sid
