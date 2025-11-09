# backend/api/thevoice/answer.py
# CAB-konform, persona-aware, Anti‑Probe (V5), kompatibel mit eurer Core-Struktur.
from __future__ import annotations

import logging, os, uuid
import re
import importlib
from typing import Callable, Optional

from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import StreamingResponse, JSONResponse

from backend.core.llm.response import generate_response, generate_sun_article  # NLG (Core)
from backend.core.persona import persona_manager                  # Persona-State
from backend.core.tts import generate_tts_audio_for_persona       # TTS
from backend.core.fallback import load_fallback                   # Audio-Fallback
from backend.core.guards.ethics import embedding_guard             # Input-Guard
from backend.core import embeddings                                # FAISS select_chunks
from backend.core.guards import friendly_refusal_text, sun_refusal_article
from backend.core.persona import session as session_state
from scripts import log_session
from backend.core.auth_django import get_user_id_from_request

router = APIRouter()
log = logging.getLogger("crownland.answer")
BOT_NAME = "thevoice"
REST_SOURCE = "rest"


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
        sid = (log_session.extract_session_id(request) or "").strip()
    except Exception as exc:
        log.warning("Could not extract session id: %s", exc)
        sid = ""
    if not sid:
        sid = str(uuid.uuid4())

    header_text_only = _bool_from_header(request.headers.get("X-Text-Only"))
    if header_text_only is not None:
        session_state.session_override_set(sid, text_only=header_text_only)

    # Persona context (voice personas for this endpoint)
    try:
        persona_info = persona_manager.current(sid)
    except Exception as exc:
        log.warning("persona_manager.current failed for %s: %s", sid, exc)
        persona_info = None
    if persona_info is None:
        try:
            persona_info = persona_manager.activate(sid, "sun")
        except Exception as exc:
            log.warning("persona_manager.activate fallback failed: %s", exc)
            persona_info = None

    persona = getattr(persona_info, "name", "neutral")
    io_mode = getattr(persona_info, "io_mode", "voice")
    voice_id = getattr(persona_info, "voice_id", None)
    io_mode_value = (io_mode or "").strip().lower()

    # Ensure session log exists (idempotent)
    try:
        log_session.start(sid, persona, io_mode, user_id=user_id, source=REST_SOURCE)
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
            source=REST_SOURCE,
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
            source=REST_SOURCE,
        )
    except Exception:
        pass

    # Log user prompt (best-effort)
    try:
        log_session.log_user_prompt(
            BOT_NAME,
            sid,
            filtered,
            source=REST_SOURCE,
            persona=persona,
            io_mode=io_mode,
            user_id=user_id,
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
                source=REST_SOURCE,
            )
        except Exception:
            pass

        persona_key = (persona or "").strip().lower()
        if persona_key in {"vancouver sun", "the vancouver sun", "sun"} and io_mode_value.startswith("text"):
            article = sun_refusal_article(filtered)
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
                    source=REST_SOURCE,
                    persona=persona,
                    io_mode=io_mode,
                    user_id=user_id,
                )
            except Exception:
                pass
            return JSONResponse(bot_payload, headers={"X-Session-ID": sid})

        refusal_text = friendly_refusal_text(persona)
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
                source=REST_SOURCE,
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
            )
        except Exception:
            pass
        return JSONResponse(bot_payload, headers={"X-Session-ID": sid})

    # Grounding via persona-aware FAISS
    try:
        log_session.log_event(
            BOT_NAME,
            sid,
            {
                "name": "rag_query",
                "persona": persona,
                "top_k": 6,
                "query_preview": (filtered or "")[:240],
            },
            persona=persona,
            io_mode=io_mode,
            source=REST_SOURCE,
        )
    except Exception:
        pass

    chunks = embeddings.select_chunks(filtered, persona, top_k=6)
    context_block = ""
    if chunks:
        try:
            log_session.log_event(
                BOT_NAME,
                sid,
                {"name": "retrieval", "chunks": chunks},
                persona=persona,
                io_mode=io_mode,
                source=REST_SOURCE,
            )
        except Exception:
            pass
        try:
            dbg = embeddings.debug_retrieve(filtered, persona, top_k=6)
            log_session.log_event(
                BOT_NAME,
                sid,
                {"name": "retrieval_debug", "persona": persona, "debug": dbg},
                persona=persona,
                io_mode=io_mode,
                source=REST_SOURCE,
            )
        except Exception:
            pass
        context_block = embeddings.get_context(chunks)

    if io_mode_value.startswith("text"):
        try:
            article = generate_sun_article(filtered, context_block)
            article_payload = article.model_dump() if hasattr(article, "model_dump") else article
            bot_payload = {
                "type": "bot_response",
                "format": "sun_article",
                "data": article_payload,
            }
        except Exception as exc:
            log.warning("generate_sun_article failed: %s — falling back to text", exc)
            bot_payload = {
                "type": "bot_response",
                "format": "text",
                "data": {
                    "persona": persona,
                    "text": filtered,
                },
            }
        try:
            log_session.log_bot_response(
                BOT_NAME,
                sid,
                {"format": bot_payload["format"], "data": bot_payload["data"]},
                source=REST_SOURCE,
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
            )
        except Exception:
            pass
        return JSONResponse(bot_payload, headers={"X-Session-ID": sid})

    def _resolve_answer_text():
        try:
            return generate_response(
                filtered,
                persona,
                grounding=chunks,
                session_id=sid,
                mode=io_mode,
                bot=BOT_NAME,
            )
        except Exception as e:
            log.warning("generate_response failed: %s — echoing user text", e)
            return filtered

    answer_text = None

    # TTS (Streaming bevorzugt)
    from backend.core.tts import astream_tts_for_persona, generate_tts_audio_for_persona
    use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
    enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}

    if use_streaming and enable_realtime:
        from backend.core.llm.voice_stream import (
            VoiceStreamCallbacks,
            VoiceStreamPipeline,
            VoiceStreamError,
        )

        voice_state = {
            "text": "",
            "audio_bytes": 0,
            "audio_started": False,
            "failed": False,
        }

        async def _cb_text_end(text: str):
            voice_state["text"] = text or ""

        async def _cb_audio_start(_: str):
            voice_state["audio_started"] = True

        async def _cb_audio_end(total: int):
            voice_state["audio_bytes"] = int(total or 0)

        async def _cb_error(exc: Exception):
            log.warning("Voice streaming error: %s", exc)
            voice_state["failed"] = True

        callbacks = VoiceStreamCallbacks(
            on_text_end=_cb_text_end,
            on_audio_start=_cb_audio_start,
            on_audio_end=_cb_audio_end,
            on_error=_cb_error,
        )

        pipeline = VoiceStreamPipeline(
            filtered,
            persona,
            grounding=chunks,
            mode=io_mode,
            session_id=sid,
            bot=BOT_NAME,
            source=REST_SOURCE,
            user_id=user_id,
            temperature=0.3,
            callbacks=callbacks,
            auto_retrieve=False,
        )

        async def _voice_stream():
            try:
                async for chunk in pipeline.stream_audio():
                    yield chunk
            except VoiceStreamError:
                voice_state["failed"] = True
                if voice_state["audio_started"]:
                    try:
                        log_session.log_event(
                            BOT_NAME,
                            sid,
                            {
                                "name": "bot_audio",
                                "content_type": "audio",
                                "bytes": voice_state["audio_bytes"],
                                "realtime_error": True,
                            },
                            persona=persona,
                            io_mode=io_mode,
                            source=REST_SOURCE,
                        )
                    except Exception:
                        pass
                    return

                fallback_text = generate_response(
                    filtered,
                    persona,
                    grounding=chunks,
                    session_id=sid,
                    mode=io_mode,
                    bot=BOT_NAME,
                )
                if isinstance(fallback_text, dict):
                    fallback_text = fallback_text.get("text") or fallback_text.get("data", {}).get("text") or ""
                fallback_text = str(fallback_text or "")

                if fallback_text:
                    try:
                        log_session.log_bot_response(
                            BOT_NAME,
                            sid,
                            {"text": fallback_text},
                            source=REST_SOURCE,
                            persona=persona,
                            user_id=user_id,
                            io_mode=io_mode,
                        )
                    except Exception:
                        pass

                audio_blob = generate_tts_audio_for_persona(fallback_text, persona)
                if not audio_blob:
                    fb = load_fallback(persona)
                    if not fb:
                        raise HTTPException(status_code=503, detail="TTS and fallback unavailable")
                    audio_blob = fb

                voice_state["audio_bytes"] = len(audio_blob or b"")

                try:
                    log_session.log_event(
                        BOT_NAME,
                        sid,
                        {
                            "name": "bot_audio",
                            "content_type": "audio",
                            "bytes": len(audio_blob),
                            "realtime_fallback": True,
                        },
                        persona=persona,
                        io_mode=io_mode,
                        source=REST_SOURCE,
                    )
                except Exception:
                    pass
                yield audio_blob
            else:
                text_payload = voice_state["text"] or pipeline.final_text
                if text_payload:
                    try:
                        log_session.log_bot_response(
                            BOT_NAME,
                            sid,
                            {"text": text_payload},
                            source=REST_SOURCE,
                            persona=persona,
                            user_id=user_id,
                            io_mode=io_mode,
                        )
                    except Exception:
                        pass
                try:
                    log_session.log_event(
                        BOT_NAME,
                        sid,
                        {
                            "name": "bot_audio",
                            "content_type": "audio",
                            "bytes": voice_state["audio_bytes"],
                            "realtime": True,
                        },
                        persona=persona,
                        io_mode=io_mode,
                        source=REST_SOURCE,
                    )
                except Exception:
                    pass

        return StreamingResponse(
            _voice_stream(),
            media_type="audio/mpeg",
            headers={
                "Content-Disposition": "inline; filename=output.mp3",
                "X-Session-ID": sid,
            },
        )
    elif use_streaming:
        if answer_text is None:
            answer_text = _resolve_answer_text()
        async def _gen():
            got = False
            try:
                async for chunk in astream_tts_for_persona(answer_text, persona):
                    if chunk:
                        got = True
                        yield chunk
            finally:
                if not got:
                    return
        try:
            log_session.log_bot_response(
                BOT_NAME,
                sid,
                {"text": answer_text},
                source=REST_SOURCE,
                persona=persona,
                user_id=user_id,
                io_mode=io_mode,
            )
        except Exception:
            pass
        return StreamingResponse(
            _gen(),
            media_type="audio/mpeg",
            headers={
                "Content-Disposition": "inline; filename=output.mp3",
                "X-Session-ID": sid,
            },
        )

    # Fallback: non-streaming
    if answer_text is None:
        answer_text = _resolve_answer_text()

    audio = generate_tts_audio_for_persona(answer_text, persona)
    if not audio:
        fb = load_fallback(persona)
        if fb:
            audio = fb

    if not audio:
        raise HTTPException(status_code=503, detail="TTS and fallback unavailable")

    # Log bot response (audio length via helper)
    try:
        log_session.log_bot_response(BOT_NAME, sid, audio, source=REST_SOURCE, persona=persona, user_id=user_id)
    except Exception:
        pass

    return StreamingResponse(
        iter([audio]),
        media_type="audio/mpeg",
        headers={
            "Content-Disposition": "inline; filename=output.mp3",
            "X-Session-ID": sid,
        },
    )



# -------------------------
# Smoke-Test (lokal)
# -------------------------
def run_answer_smoke() -> str:
    # Nur Signature/Imports prüfen — kein echter HTTP-Call
    _ = _IS_PROBE("How are you today?")
    return "answer.py::run_answer_smoke OK"
