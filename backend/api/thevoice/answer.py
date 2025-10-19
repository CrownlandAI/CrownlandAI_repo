# backend/api/thevoice/answer.py
# CAB-konform, persona-aware, Anti‑Probe (V5), kompatibel mit eurer Core-Struktur.
from __future__ import annotations

import logging, os
import re
import importlib
from typing import Callable, Optional

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse

from backend.core.response import generate_response  # NLG (Core)  
from backend.core.persona_manager import persona_manager          # Persona-State
from backend.core.tts import generate_tts_audio_for_persona       # TTS
from backend.core.fallback import load_fallback                   # Audio-Fallback
from backend.core.ethics import embedding_guard                   # Input-Guard
from backend.core import embeddings, refusals                      # FAISS select_chunks + refusals
from backend.core import state as session_state
from scripts import log_session
from backend.core.auth_django import get_user_id_from_request

router = APIRouter()
log = logging.getLogger("crownland.answer")
BOT_NAME = "thevoice"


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


def _bool_from_header(value: str | None) -> Optional[bool]:
    if value is None:
        return None
    v = str(value).strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return None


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

    header_text_only = _bool_from_header(request.headers.get("X-Text-Only"))
    if header_text_only is not None:
        session_state.session_override_set(sid, text_only=header_text_only)

    # Persona context (voice personas for this endpoint)
    try:
        persona_info = persona_manager.current()
    except Exception:
        persona_info = None
    persona = getattr(persona_info, "name", "neutral")
    io_mode = getattr(persona_info, "io_mode", "voice")
    voice_id = getattr(persona_info, "voice_id", None)

    # Ensure session log exists (idempotent)
    try:
        log_session.start(sid, persona, io_mode, user_id=user_id, source="voice")
    except Exception:
        pass

    # Telemetry: persona selection & input guard summary
    try:
        log_session.log_event(
            BOT_NAME,
            sid,
            {
                "type": "persona_selected",
                "persona": persona,
                "io_mode": io_mode,
                "voice_id": voice_id,
            },
            persona=persona,
            io_mode=io_mode,
            source="voice",
        )
    except Exception:
        pass

    try:
        log_session.log_event(
            BOT_NAME,
            sid,
            {
                "type": "input_guard",
                "raw_chars": len(raw or ""),
                "clean_chars": len(filtered or ""),
                "changed": (raw or "") != (filtered or ""),
                "raw_preview": (raw or "")[:240],
                "clean_preview": (filtered or "")[:240],
            },
            persona=persona,
            io_mode=io_mode,
            source="voice",
        )
    except Exception:
        pass

    # Log user prompt (best-effort)
    try:
        log_session.log_user_prompt(
            BOT_NAME,
            sid,
            filtered,
            source="voice",
            persona=persona,
            django_user_id=user_id,
            io_mode=io_mode,
        )
    except Exception:
        pass

    # Anti‑Probe V5 (CAB BR-15..21)
    if _IS_PROBE(filtered):
        event_payload = {
            "type": "anti_probe",
            "persona": persona,
            "io_mode": io_mode,
            "source": "V5-anti_probe_detection",
            "preview": filtered[:240],
        }
        try:
            log_session.log_event(
                BOT_NAME,
                sid,
                event_payload,
                persona=persona,
                io_mode=io_mode,
                source="voice",
            )
        except Exception:
            pass

        persona_key = (persona or "").strip().lower()
        io_mode_value = (io_mode or "").strip().lower()
        if persona_key in {"vancouver sun", "the vancouver sun", "sun"} and io_mode_value.startswith("text"):
            article = refusals.sun_refusal_article(filtered)
            bot_payload = {
                "type": "bot_response",
                "format": "sun_article",
                "data": article.model_dump(),
            }
            try:
                log_session.log_bot_response(
                    BOT_NAME,
                    sid,
                    {"format": "sun_article", "data": bot_payload["data"]},
                    source="voice",
                    persona=persona,
                    django_user_id=user_id,
                    io_mode=io_mode,
                )
            except Exception:
                pass
            return bot_payload

        refusal_text = refusals.friendly_refusal_text(persona)
        bot_payload = {
            "type": "bot_response",
            "format": "text",
            "data": {
                "persona": persona,
                "text": refusal_text,
            },
        }
        try:
            log_session.log_bot_response(
                BOT_NAME,
                sid,
                {"format": "text", "data": bot_payload["data"]},
                source="voice",
                persona=persona,
                django_user_id=user_id,
                io_mode=io_mode,
            )
        except Exception:
            pass
        return bot_payload

    # Grounding via persona-aware FAISS
    # RAG debug
    try:
        log_session.log_event(BOT_NAME, sid, {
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
            log_session.log_event(BOT_NAME, sid, {"type": "retrieved_chunks", "chunks": chunks})
        except Exception:
            pass
        try:
            dbg = embeddings.debug_retrieve(filtered, persona, top_k=6)
            log_session.log_event(BOT_NAME, sid, {"type": "rag_debug", "persona": persona, "debug": dbg})
        except Exception:
            pass

    # NLG (Core)
    try:
        answer_text = generate_response(
            filtered,
            persona,
            grounding=chunks,
            session_id=sid,
            mode=io_mode,
            bot=BOT_NAME,
        )  # -> str or dict
    except Exception as e:
        log.warning("generate_response failed: %s — echoing user text", e)
        answer_text = filtered

    if isinstance(answer_text, dict):
        resp_format = answer_text.get("format") if isinstance(answer_text, dict) else None
        data = answer_text.get("data") if isinstance(answer_text, dict) else None
        payload = {"format": resp_format, "data": data} if resp_format else answer_text
        try:
            log_session.log_bot_response(
                BOT_NAME,
                sid,
                payload,
                source="voice",
                persona=persona,
                django_user_id=user_id,
                io_mode=io_mode,
            )
        except Exception:
            pass
        return answer_text

    if str(io_mode).strip().lower().startswith("text"):
        payload = {
            "type": "response_text",
            "persona": persona,
            "text": answer_text,
        }
        try:
            log_session.log_bot_response(
                BOT_NAME,
                sid,
                {"format": "text", "data": payload},
                source="voice",
                persona=persona,
                django_user_id=user_id,
                io_mode=io_mode,
            )
        except Exception:
            pass
        return payload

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
            log_session.log_bot_response(BOT_NAME, sid, {"text": answer_text}, source="voice", persona=persona, django_user_id=user_id)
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
        log_session.log_bot_response(BOT_NAME, sid, audio, source="voice", persona=persona, django_user_id=user_id)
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
