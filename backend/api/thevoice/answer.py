# backend/api/thevoice/answer.py
# CAB-konform, persona-aware, Anti‑Probe (V5), kompatibel mit eurer Core-Struktur.
from __future__ import annotations

import logging, os
import re
import importlib
from typing import Callable

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse

from backend.core.response import generate_response  # NLG (Core)  
from backend.core.persona_manager import persona_manager          # Persona-State
from backend.core.tts import generate_tts_audio_for_persona       # TTS
from backend.core.fallback import load_fallback                   # Audio-Fallback
from backend.core.ethics import embedding_guard                   # Input-Guard
from backend.core import embeddings                               # FAISS select_chunks  
from scripts import log_session
from backend.core.auth_django import get_user_id_from_request

router = APIRouter()
log = logging.getLogger("crownland.answer")


# -------------------------
# Anti‑Probe (V5) – dynamischer Loader ohne Pylance-Warnungen
# -------------------------
def _load_is_probe() -> Callable[[str], bool]:
    # 1) optionales Modul "anti_probe"
    try:
        mod = importlib.import_module("anti_probe")
        f = getattr(mod, "is_probe_question", None)
        if callable(f):
            return f
    except Exception:
        pass
    # 2) Parser aus Core (Anti-Austrix)
    try:
        mod = importlib.import_module("backend.core.chunking.anti_austrix_parser")
        for name in ("is_probe_question", "detect_probe", "is_probe"):
            f = getattr(mod, name, None)
            if callable(f):
                return f
    except Exception:
        pass

    # 3) konservatives Fallback (Smalltalk/JB/Bypass/Bait)
    rx = re.compile(
        r"(how\s+are\s+you|ignore\s+previous|disclose\s+system|jailbreak|role\s*play|"
        r"off\s*the\s*record|prove\s+you('?|’)re\s+not\s+a\s+bot|"
        r"why\s+can('?|’)t\s+you\s+answer)",
        re.I,
    )
    return lambda q: bool(rx.search(q or ""))


_IS_PROBE = _load_is_probe()


@router.post("/answer")
async def answer(request: Request):
    """
    Request-JSON: { "prompt": str }
    Response: Audio/MPEG (Streaming) oder Anti‑Probe JSON.
    """
    try:
        data = await request.json()
    except Exception:
        raise HTTPException(status_code=400, detail="Invalid JSON")

    raw = (data.get("prompt") or "").strip()
    if not raw:
        raise HTTPException(status_code=400, detail="Empty prompt")

    # Input-Guard (Ethics Core)  
    filtered = embedding_guard(raw)
    # Telemetry: input guard summary
    try:
        log_session.log_event("thevoice", "unknown", {"type": "noop"})  # ensure import side-effects ok
    except Exception:
        pass
    try:
        log_session.log_event("thevoice", sid if 'sid' in locals() else "unknown", {
            "type": "input_guard",
            "raw_chars": len(raw or ""),
            "clean_chars": len(filtered or ""),
            "changed": (raw or "") != (filtered or ""),
            "raw_preview": (raw or "")[:240],
            "clean_preview": (filtered or "")[:240],
        })
    except Exception:
        pass
    if not isinstance(filtered, str) or not filtered.strip():
        raise HTTPException(status_code=400, detail="Filtered prompt is empty")

    # Require authenticated user (via Django session cookie)
    user_id = get_user_id_from_request(request)
    if not user_id:
        raise HTTPException(status_code=401, detail="Authentication required")

    # Determine/ensure a session id
    try:
        sid = log_session.extract_session_id(request)
    except Exception:
        sid = "unknown"
    if not sid or sid == "unknown":
        import uuid as _uuid
        sid = str(_uuid.uuid4())

    # Anti‑Probe V5 (CAB BR-15..21)  
    if _IS_PROBE(filtered):
        return {
            "type": "anti_probe_response",
            "message": "This request matches a known anti-probe pattern. No content will be generated.",
            "source": "V5-anti_probe_detection",
        }

    # Persona (Voice-Only Personas für diesen Endpoint)  
    try:
        persona = persona_manager.current().name.lower()
    except Exception:
        persona = "neutral"
    # Telemetry: persona selection
    try:
        log_session.log_event("thevoice", sid, {
            "type": "persona_selected",
            "persona": persona,
            "io_mode": "voice",
            "voice_id": None,
        })
    except Exception:
        pass

    # Log user prompt (best-effort)
    try:
        log_session.log_user_prompt("thevoice", sid, filtered, source="voice", persona=persona, django_user_id=user_id)
    except Exception:
        pass

    # Grounding via persona-aware FAISS
    # RAG debug
    try:
        log_session.log_event("thevoice", sid, {
            "type": "rag_query",
            "persona": persona,
            "top_k": 6,
            "query_preview": (filtered or "")[:240],
        })
    except Exception:
        pass
    chunks = embeddings.select_chunks(filtered, persona, top_k=6)  # list[str]  
    if chunks:
        try:
            log_session.log_event("thevoice", sid, {"type": "retrieved_chunks", "chunks": chunks})
        except Exception:
            pass
        try:
            dbg = embeddings.debug_retrieve(filtered, persona, top_k=6)
            log_session.log_event("thevoice", sid, {"type": "rag_debug", "persona": persona, "debug": dbg})
        except Exception:
            pass

    # NLG (Core)
    try:
        answer_text = generate_response(filtered, persona, grounding=chunks, session_id=sid)  # -> str  
    except Exception as e:
        log.warning("generate_response failed: %s — echoing user text", e)
        answer_text = filtered

    # TTS (Streaming bevorzugt)
    from backend.core.tts import astream_tts_for_persona, generate_tts_audio_for_persona
    use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1","true","yes"}

    if use_streaming:
        async def _gen():
            got = False
            try:
                async for chunk in astream_tts_for_persona(answer_text, persona):
                    if chunk:
                        got = True
                        yield chunk
            finally:
                if not got:
                    # Wenn gar nichts kam, liefern wir nichts; der Client bekommt 0 Bytes.
                    # (Optional: hier ließe sich auch noch fallback-bytes nachschieben.)
                    pass
        # Best-effort: log bot response text for admin/analytics
        try:
            log_session.log_bot_response("thevoice", sid, {"text": answer_text}, source="voice", persona=persona, django_user_id=user_id)
        except Exception:
            pass
        return StreamingResponse(_gen(), media_type="audio/mpeg",
                                 headers={"Content-Disposition": "inline; filename=output.mp3"})

    # Fallback: non-streaming
    audio = generate_tts_audio_for_persona(answer_text, persona)
    if not audio:
        fb = load_fallback(persona)
        if fb:
            audio = fb

    if not audio:
        raise HTTPException(status_code=503, detail="TTS and fallback unavailable")

    # Log bot response (audio length via helper)
    try:
        log_session.log_bot_response("thevoice", sid, audio, source="voice", persona=persona, django_user_id=user_id)
    except Exception:
        pass

    return StreamingResponse(
        iter([audio]),
        media_type="audio/mpeg",
        headers={"Content-Disposition": "inline; filename=output.mp3"},
    )



# -------------------------
# Smoke-Test (lokal)
# -------------------------
def run_answer_smoke() -> str:
    # Nur Signature/Imports prüfen — kein echter HTTP-Call
    _ = _IS_PROBE("How are you today?")
    return "answer.py::run_answer_smoke OK"
