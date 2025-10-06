# backend/api/thevoice/persona_handler.py
from typing import Optional
from fastapi import APIRouter, Request, HTTPException
from pydantic import BaseModel
import logging

from backend.core.persona_manager import persona_manager, resolve_voice_id  # <- SSOT
from backend.core import state as session_state
# (alt) from backend.core.persona import resolve_voice_id  # ❌ nicht mehr nutzen

router_persona = APIRouter()
log = logging.getLogger("crownland.persona")


class PersonaRequest(BaseModel):
    persona: Optional[str] = None
    voice: Optional[str] = None
    lang: Optional[str] = None


def _bool_from_header(value: str | None) -> Optional[bool]:
    if value is None:
        return None
    v = str(value).strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return None


@router_persona.post("/persona")
async def set_persona(request: Request, payload: PersonaRequest):
    """
    Erwartet Header: X-Session-ID (verpflichtend)
    Body (optional): { "persona": "young", "voice": "<alias|id>", "lang": "en" }
    """
    sid = request.headers.get("X-Session-ID")
    if not sid:
        raise HTTPException(status_code=400, detail="Missing X-Session-ID")

    persona_name = (payload.persona or "").strip().lower()
    if not persona_name:
        raise HTTPException(status_code=400, detail="Missing persona")

    header_text_only = _bool_from_header(request.headers.get("X-Text-Only"))
    if header_text_only is not None:
        session_state.session_override_set(sid, text_only=header_text_only)

    voice_id: Optional[str] = None
    if payload.voice:
        try:
            voice_id = resolve_voice_id(payload.voice)  # YAML‑basiert
        except Exception as e:
            raise HTTPException(status_code=400, detail=f"Invalid voice: {e}")

    try:
        info = persona_manager.activate(
            session_id=sid,
            persona=persona_name,
            lang=payload.lang or "en",
            voice_id=voice_id,
        )
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Could not set persona: {e}")

    log.debug("SID used in response: %r", sid)

    return {
        "type": "persona_ack",
        "persona": getattr(info, "name", persona_name),
        "voice_id": getattr(info, "voice_id", voice_id),
        "io_mode": getattr(info, "io_mode", "voice"),
        "session_id": sid,
        "lang": getattr(info, "lang", payload.lang or "en"),
    }
