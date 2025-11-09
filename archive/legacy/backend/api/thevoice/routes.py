from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from fastapi.responses import StreamingResponse, JSONResponse
from datetime import datetime

from backend.api.thevoice.ws_stream import ws_router
from backend.api.thevoice.asr import router as asr_router
from backend.api.thevoice.answer import router as answer_router

# ✨ NEU: Preload-Router einbinden
from backend.api.thevoice.preload_http import router as preload_http_router
from backend.api.thevoice.ws_preload   import ws_router_preload

from backend.core.persona import resolve_voice_id
from backend.core.persona import session as session_state
from backend.core.embeddings import load_index
from legacy.backend.core.replay import replay_to
from backend.core.tts import generate_tts_audio
from backend.core.memory import log_turn  # Logging-Modul

router = APIRouter()

@router.get("/health")
def health():
    return {"status": "ok", "service": "crownland"}

@router.get("/stream", response_class=JSONResponse)
def tts_stream_status():
    return {"status": "ready"}

class PersonaIn(BaseModel):
    persona: str

@router.post("/persona")
def set_persona(inp: PersonaIn):
    voice_id = resolve_voice_id(inp.persona)
    if not voice_id:
        raise HTTPException(status_code=409, detail="persona/voice-unconfigured")
    return {"persona": inp.persona.lower(), "voice_id": voice_id}

@router.post("/interrupt")
def interrupt():
    return session_state.interrupt()

@router.get("/state")
def state():
    bound, idx, store = load_index("thevoice")
    return {"embeddings": {"bound": bound, "index": idx, "store": store}}

@router.post("/replay")
def replay_audio(persona: dict):
    name = persona.get("persona")
    if not name:
        raise HTTPException(status_code=400, detail="persona missing")

    text = replay_to(name)
    if not text:
        raise HTTPException(status_code=409, detail="replay unavailable")

    audio = generate_tts_audio(text, name)
    if not audio or len(audio) < 1000:
        raise HTTPException(status_code=502, detail="TTS failed during replay")

    # CAB V4: Logging
    log_turn(
        session_id="thevoice",
        input_text=text,
        persona=name,
        fallback_used=False,
        audio_bytes=audio
    )

    return StreamingResponse(iter([audio]), media_type="audio/mpeg")

@router.get("/tts/test")
def tts_test():
    audio = generate_tts_audio("This is a system test of the TTS module.", "young")

    # CAB V4: Logging (Testlauf)
    log_turn(
        session_id="thevoice",
        input_text="TTS test phrase",
        persona="young",
        fallback_used=False,
        audio_bytes=audio
    )

    return {"audio_length": len(audio)}

# WebSocket
router.include_router(ws_router, prefix="")

# ASR
router.include_router(asr_router, prefix="")

# Answer
router.include_router(answer_router, prefix="")

# ✨ NEU: Preload (HTTP + WS)
router.include_router(preload_http_router, prefix="")
router.include_router(ws_router_preload,   prefix="")
