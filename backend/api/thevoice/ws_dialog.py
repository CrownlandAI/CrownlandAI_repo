# backend/api/thevoice/ws_dialog.py
# WebSocket-Dialog – persona-aware, grounding-aware, Anti-Probe (V5),
# Sun (Text-Only), TEXT_ONLY zur Laufzeit, konsistentes Text-Logging.

from __future__ import annotations

import asyncio
import importlib
import inspect
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from typing import Callable, Optional, List, Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from backend.core.asr import get_active_backend_name, transcribe_audio
from backend.core.persona import persona_manager
from backend.core.persona import session as session_state
from backend.core import embeddings
from backend.core import metrics as core_metrics
from backend.core.guards import friendly_refusal_text, sun_refusal_article
from backend.core.llm.response import generate_sun_article, generate_response
from backend.core.memory import log_turn
from backend.core.session_memory import SessionMemory, build_memory_sections
from backend.core.guards.ethics import embedding_guard
from backend.api.voice_stream_handler import VoiceTurnTelemetry, handle_voice_turn
from scripts import log_session

ws_router_dialog = APIRouter()
BOT_NAME = "thevoice"
log = logging.getLogger("crownland.dialog")


def _is_text_only() -> bool:
    """Liest TEXT_ONLY zur Laufzeit aus der ENV."""
    return os.getenv("TEXT_ONLY", "").strip().lower() in {"1", "true", "yes"}


def _bool_from_header(value: str | None) -> Optional[bool]:
    if value is None:
        return None
    v = str(value).strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return None


def _session_text_only(session_id: str) -> bool:
    overrides = session_state.session_override_get(session_id)
    if overrides.get("text_only"):
        return True
    return _is_text_only()


def _load_is_probe() -> Callable[[str], bool]:
    try:
        mod = importlib.import_module("anti_probe")
        f = getattr(mod, "is_probe_question", None)
        if callable(f):
            return f
    except Exception:
        pass
    try:
        mod = importlib.import_module("backend.core.chunking.anti_austrix_parser")
        for name in ("is_probe_question", "detect_probe", "is_probe"):
            f = getattr(mod, name, None)
            if callable(f):
                return f
    except Exception:
        pass
    rx = re.compile(
        r"(how\s+are\s+you|ignore\s+previous|disclose\s+system|jailbreak|role\s*play|"
        r"off\s*the\s*record|prove\s+you('?|’)re\s+not\s+a\s+bot|"
        r"why\s+can('?|’)t\s+you\s+answer)",
        re.I,
    )
    return lambda q: bool(rx.search(q or ""))


_IS_PROBE = _load_is_probe()

SESSION_MEMORIES: Dict[str, SessionMemory] = {}


@dataclass
class AudioCaptureState:
    """In-flight audio upload over the dialog WebSocket."""

    mime_type: str
    buffer: bytearray
    chunk_count: int
    started_at: float

    def append(self, data: bytes, *, max_bytes: int) -> None:
        if len(self.buffer) + len(data) > max_bytes:
            raise ValueError("audio payload exceeds configured limit")
        self.buffer.extend(data)
        self.chunk_count += 1

    @property
    def size(self) -> int:
        return len(self.buffer)

    def snapshot(self) -> bytes:
        return bytes(self.buffer)


@dataclass
class AudioTranscriptionMeta:
    """Lightweight record describing a completed ASR transcription."""

    backend: str
    model: str | None
    ws_chunks: int
    byte_count: int
    chunk_count: int
    processing_ms: int
    latency_ms: int
    api_latency_ms: int
    mime_type: str
    duration_seconds: float | None
    cost_usd: float | None
    retries: int
    source_format: str | None


_WS_AUDIO_MAX_BYTES_DEFAULT = 23 * 1024 * 1024  # ~23 MB to stay below Whisper limit
_WS_AUDIO_MIN_BYTES_DEFAULT = 2048


def _jsonable(obj):
    """Konvertiert Objekte robust in JSON-fähige Strukturen."""
    try:
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        if isinstance(obj, (dict, list, str, int, float, bool)) or obj is None:
            return obj
        return json.loads(json.dumps(obj, default=str))
    except Exception:
        return {"type": "unserializable", "repr": repr(obj), "class": obj.__class__.__name__}


_META_WHO_REGEX = re.compile(r"\bwho\s+is\s+(he|she|they|it|this|that|them|him|her)\b", re.IGNORECASE)
_META_TOPIC_REGEX = re.compile(
    r"\bwhat\s+(?:were|was|are)\s+(?:we|i)\s+talking\s+about\b|\bwhat\s+did\s+we\s+(?:talk|discuss)\b|"
    r"\bwhat\s+was\s+the\s+topic\b|\bremind\s+me\s+what\s+we\s+(?:talked|were\s+talking)\s+about\b",
    re.IGNORECASE,
)
_META_FILLER_PREFIXES = ("no ", "nah ", "well ", "okay ", "ok ", "so ", "and ", "but ", "uh ", "um ", "hey ", "yo ")


def _detect_meta_request(text: str) -> Optional[str]:
    raw = (text or "").strip()
    low = raw.lower()
    stripped = True
    while stripped and low:
        stripped = False
        for prefix in _META_FILLER_PREFIXES:
            if low.startswith(prefix):
                low = low[len(prefix):].lstrip()
                stripped = True
                break
    if not low:
        return None
    if _META_WHO_REGEX.search(low):
        return "who_pronoun"
    if _META_TOPIC_REGEX.search(low):
        return "topic_recap"
    return None


async def _maybe_await(x):
    """Awaitet Coroutines, gibt sonst das Objekt zurück."""
    if inspect.isawaitable(x):
        return await x
    return x




@ws_router_dialog.websocket("/ws/dialog")
async def thevoice_dialog(ws: WebSocket):
    await ws.accept()
    sid = str(uuid.uuid4())
    ws.state.sid = sid
    ws.state.interrupt_requested = False
    memory = SessionMemory()
    SESSION_MEMORIES[sid] = memory

    header_flag = ws.headers.get("X-Text-Only") or ws.headers.get("x-text-only")
    parsed_flag = _bool_from_header(header_flag)
    if parsed_flag is not None:
        session_state.session_override_set(sid, text_only=parsed_flag)

    user_id = ws.headers.get("X-User-ID") or ws.query_params.get("user")

    await ws.send_json({"type": "ready", "sid": sid})

    max_audio_bytes = _WS_AUDIO_MAX_BYTES_DEFAULT
    raw_max = os.getenv("WS_AUDIO_MAX_BYTES")
    if raw_max:
        try:
            value = int(raw_max)
            if value > 0:
                max_audio_bytes = value
        except (TypeError, ValueError):
            log.warning("Invalid WS_AUDIO_MAX_BYTES %r; using default %s", raw_max, max_audio_bytes)

    min_audio_bytes = _WS_AUDIO_MIN_BYTES_DEFAULT
    raw_min = os.getenv("WS_AUDIO_MIN_BYTES")
    if raw_min:
        try:
            value = int(raw_min)
            if value > 0:
                min_audio_bytes = value
        except (TypeError, ValueError):
            log.warning("Invalid WS_AUDIO_MIN_BYTES %r; using default %s", raw_min, min_audio_bytes)

    audio_state: AudioCaptureState | None = None

    async def process_user_input(user_input: str, *, asr_meta: AudioTranscriptionMeta | None = None) -> None:
        if not (user_input or '').strip():
            await ws.send_json({"type": "diagnostic", "stage": "input", "level": "warn", "detail": "empty"})
            return
        ws.state.interrupt_requested = False

        latency_breakdown: Dict[str, Optional[int]] = {}

        guard_started = time.perf_counter()
        filtered_candidate = embedding_guard(user_input)
        guard_latency_ms = int((time.perf_counter() - guard_started) * 1000)
        latency_breakdown["guard"] = guard_latency_ms
        if not isinstance(filtered_candidate, str) or not filtered_candidate.strip():
            safe_text = (user_input or '').strip().replace("\r", " ").replace("\n", " ")
            filtered_text = safe_text[:500]
        else:
            filtered_text = filtered_candidate

        try:
            info = persona_manager.current(ws.state.sid)
        except Exception:
            info = None

        persona = getattr(info, "name", "neutral")
        io_mode = getattr(info, "io_mode", "voice")

        try:
            log_session.start(ws.state.sid, persona, io_mode, user_id=user_id, source="ws")
        except Exception:
            pass

        if asr_meta:
            try:
                latency_breakdown["asr"] = asr_meta.latency_ms or asr_meta.processing_ms
                await _maybe_await(
                    log_session.log_event(
                        BOT_NAME,
                        ws.state.sid,
                        {
                            "type": "asr_result",
                            "bytes": asr_meta.byte_count,
                            "text_preview": (filtered_text or '')[:240],
                            "chars": len(filtered_text or ''),
                            "backend": asr_meta.backend,
                            "backend_model": asr_meta.model,
                            "ws_chunks": asr_meta.ws_chunks,
                            "chunks": asr_meta.chunk_count,
                            "processing_ms": asr_meta.processing_ms,
                            "latency_ms": asr_meta.latency_ms,
                            "api_latency_ms": asr_meta.api_latency_ms,
                            "mime_type": asr_meta.mime_type,
                            "duration_seconds": asr_meta.duration_seconds,
                            "cost_usd": asr_meta.cost_usd,
                            "retries": asr_meta.retries,
                            "source_format": asr_meta.source_format,
                        },
                        persona=persona,
                        io_mode=io_mode,
                        source="ws",
                    )
                )
            except Exception:
                pass

        await _maybe_await(
            log_session.log_user_prompt(
                BOT_NAME,
                ws.state.sid,
                filtered_text,
                source="ws",
                user_id=user_id,
                persona=persona,
                io_mode=io_mode,
            )
        )

        if _IS_PROBE(filtered_text):
            event_payload = {
                "type": "anti_probe",
                "persona": persona,
                "io_mode": io_mode,
                "source": "V5-anti_probe_detection",
                "preview": filtered_text[:240],
            }
            await _maybe_await(
                log_session.log_event(
                    BOT_NAME,
                    ws.state.sid,
                    event_payload,
                    persona=persona,
                    io_mode=io_mode,
                    source="ws",
                )
            )

            persona_key = (persona or '').strip().lower()
            is_sun = persona_key in {"vancouver sun", "the vancouver sun", "sun"}
            wants_text = (io_mode or '').strip().lower().startswith("text")

            if is_sun and wants_text:
                article = sun_refusal_article(filtered_text)
                article_payload = article.model_dump()
                message = {
                    "type": "bot_response",
                    "format": "sun_article",
                    "data": article_payload,
                }
                await ws.send_json(message)
                await _maybe_await(
                    log_session.log_bot_response(
                        BOT_NAME,
                        ws.state.sid,
                        {"format": "sun_article", "data": article_payload},
                        source="ws",
                        user_id=user_id,
                        persona=persona,
                        io_mode=io_mode,
                    )
                )
                await _maybe_await(
                    log_turn(
                        session_id=sid,
                        input_text=filtered_text,
                        persona=persona,
                        fallback_used=False,
                        audio_bytes=None,
                        user_id=user_id,
                    )
                )
                return

            refusal_text = friendly_refusal_text(persona)
            message = {
                "type": "bot_response",
                "format": "text",
                "data": {
                    "persona": persona,
                    "text": refusal_text,
                },
            }
            await ws.send_json(message)
            await _maybe_await(
                log_session.log_bot_response(
                    BOT_NAME,
                    ws.state.sid,
                    {"format": "text", "data": message["data"]},
                    source="ws",
                    user_id=user_id,
                    persona=persona,
                    io_mode=io_mode,
                )
            )
            await _maybe_await(
                log_turn(
                    session_id=sid,
                    input_text=filtered_text,
                    persona=persona,
                    fallback_used=False,
                    audio_bytes=None,
                    user_id=user_id,
                )
            )
            return

        text_only_override = _session_text_only(ws.state.sid)
        use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
        enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}
        text_only_mode = text_only_override or (io_mode == "text")

        await ws.send_json({"type": "interrupt"})

        meta_kind = _detect_meta_request(filtered_text)
        precomputed_response: Optional[str] = None
        if meta_kind:
            precomputed_response = memory.resolve_meta(meta_kind, persona)

        chunks: List[str] = []
        context_block = ""
        full_context = ""
        memory_sections = build_memory_sections(memory, persona, recent_limit=2)
        rag_latency_ms: Optional[int] = None
        rag_attempted = False

        use_rag = False
        if precomputed_response is None:
            use_rag = embeddings.should_use_rag(filtered_text)
            if use_rag:
                rag_attempted = True
                augmented_query = memory.build_augmented_prompt(filtered_text, persona)
                rag_started = time.perf_counter()
                try:
                    chunks = await asyncio.to_thread(
                        embeddings.select_chunks,
                        augmented_query,
                        persona,
                    )
                except Exception as exc:
                    log.warning("[dialog] select_chunks failed (%s)", exc)
                    chunks = []
                rag_latency_ms = int((time.perf_counter() - rag_started) * 1000)
                chunk_count = len(chunks)
                try:
                    core_metrics.record_rag_latency(
                        source="ws",
                        persona=persona,
                        latency_ms=rag_latency_ms,
                        chunk_count=chunk_count,
                    )
                except Exception:
                    pass
                await _maybe_await(
                    log_session.log_event(
                        BOT_NAME,
                        ws.state.sid,
                        {
                            "type": "retrieval_latency",
                            "ms": rag_latency_ms,
                            "chunks": chunk_count,
                            "attempted": True,
                        },
                        persona=persona,
                        io_mode=io_mode,
                        source="ws",
                    )
                )
                if chunks:
                    await _maybe_await(
                        log_session.log_event(
                            BOT_NAME,
                            ws.state.sid,
                            {
                                "name": "retrieval",
                                "chunks": chunks,
                            },
                            persona=persona,
                            io_mode=io_mode,
                            source="ws",
                        )
                    )
                    context_block = embeddings.get_context(chunks)
            else:
                rag_latency_ms = 0
                await _maybe_await(
                    log_session.log_event(
                        BOT_NAME,
                        ws.state.sid,
                        {
                            "type": "retrieval_latency",
                            "ms": 0,
                            "chunks": 0,
                            "attempted": False,
                        },
                        persona=persona,
                        io_mode=io_mode,
                        source="ws",
                    )
                )
        else:
            rag_latency_ms = 0

        full_context_sections: List[str] = []
        if memory_sections:
            full_context_sections.extend(memory_sections)
        if context_block:
            full_context_sections.append(context_block)
        full_context = "\n\n".join(full_context_sections).strip()

        combined_grounding: List[str] = []
        if memory_sections:
            combined_grounding.extend(memory_sections)
        if use_rag and chunks:
            combined_grounding.extend(chunks)
        grounding_payload = combined_grounding if combined_grounding else None

        if io_mode == "text":
            try:
                article = generate_sun_article(filtered_text, full_context)
                payload = _jsonable(article)
                await ws.send_json(payload)
                await _maybe_await(
                    log_turn(
                        session_id=sid,
                        input_text=filtered_text,
                        persona=persona,
                        fallback_used=False,
                        audio_bytes=None,
                    )
                )
                await _maybe_await(
                    log_session.log_bot_response(
                        BOT_NAME,
                        ws.state.sid,
                        {"format": "sun_article", "data": payload},
                        source="ws",
                        user_id=user_id,
                        persona=persona,
                        io_mode=io_mode,
                    )
                )
            except Exception:
                await ws.send_json({"type": "diagnostic", "stage": "sun", "level": "error", "detail": "article_failed"})
            return

        turn_metrics = VoiceTurnTelemetry()
        auto_retrieve = use_rag
        bot_text = await handle_voice_turn(
            ws,
            bot_name=BOT_NAME,
            persona=persona,
            filtered_text=filtered_text,
            grounding=grounding_payload,
            memory_sections=memory_sections,
            io_mode=io_mode,
            sid=ws.state.sid,
            user_id=user_id,
            source="ws",
            log_session=log_session,
            log_turn=log_turn,
            generate_response_fn=generate_response,
            use_streaming=use_streaming,
            enable_realtime=enable_realtime,
            temperature=0.3,
            precomputed_text=precomputed_response,
            should_interrupt=lambda: getattr(ws.state, "interrupt_requested", False),
            telemetry=turn_metrics,
            force_text_only=text_only_mode,
            auto_retrieve=auto_retrieve,
        )
        if bot_text:
            memory.add_turn(filtered_text, bot_text)

        if rag_latency_ms is not None:
            latency_breakdown["rag"] = rag_latency_ms
        if turn_metrics.llm_latency_ms is not None:
            latency_breakdown["llm"] = turn_metrics.llm_latency_ms
        if turn_metrics.tts_latency_ms is not None:
            latency_breakdown["tts"] = turn_metrics.tts_latency_ms

        breakdown_payload = {
            "type": "latency_breakdown",
            "stages": {k: v for k, v in latency_breakdown.items() if v is not None},
            "text_only": text_only_mode,
            "streaming": bool(turn_metrics.streaming),
            "first_text_delta_ms": turn_metrics.first_text_delta_ms,
            "audio_bytes": turn_metrics.audio_bytes,
            "tts_fallback": bool(turn_metrics.fallback_used),
            "retrieval_attempted": rag_attempted,
        }
        await _maybe_await(
            log_session.log_event(
                BOT_NAME,
                ws.state.sid,
                breakdown_payload,
                persona=persona,
                io_mode=io_mode,
                source="ws",
            )
        )
        return

    try:
        while True:
            try:
                message = await ws.receive()
            except WebSocketDisconnect:
                log.warning("WS disconnected (sid=%s)", getattr(ws.state, "sid", "n/a"))
                break
            except Exception as exc:
                log.exception("WS receive failed (sid=%s)", getattr(ws.state, "sid", "n/a"))
                try:
                    await ws.send_json({"type": "diagnostic", "stage": "ws", "level": "error", "detail": str(exc)})
                finally:
                    break

            msg_type = message.get("type")
            if msg_type == "websocket.disconnect":
                break
            if msg_type != "websocket.receive":
                continue

            text_data = message.get("text")
            bytes_data = message.get("bytes")

            if text_data is not None:
                raw_text = text_data
                payload = None
                payload_type = None
                if raw_text:
                    try:
                        candidate = json.loads(raw_text)
                    except Exception:
                        candidate = None
                    if isinstance(candidate, dict):
                        payload = candidate
                        payload_type = str(candidate.get("type") or '').strip().lower()
                if payload_type == "interrupt":
                    ws.state.interrupt_requested = True
                    reason = str(payload.get("reason") or "client").strip() or "client"
                    await ws.send_json({"type": "interrupt", "reason": reason})
                    try:
                        info = persona_manager.current(ws.state.sid)
                        persona_name = getattr(info, "name", "unknown")
                        io_mode = getattr(info, "io_mode", "voice")
                    except Exception:
                        persona_name = "unknown"
                        io_mode = "voice"
                    await _maybe_await(
                        log_session.log_event(
                            BOT_NAME,
                            ws.state.sid,
                            {"type": "interrupt", "origin": reason, "source": "client"},
                            persona=persona_name,
                            io_mode=io_mode,
                        )
                    )
                    continue
                if payload_type == "client_event":
                    event_name = str(payload.get("event") or "").strip() or "client_event"
                    payload_data = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
                    try:
                        info = persona_manager.current(ws.state.sid)
                        persona_name = getattr(info, "name", "unknown")
                        io_mode = getattr(info, "io_mode", "voice")
                    except Exception:
                        persona_name = "unknown"
                        io_mode = "voice"
                    event_body = {"type": "client_event", "name": event_name}
                    if payload_data:
                        event_body.update(payload_data)
                    await _maybe_await(
                        log_session.log_event(
                            BOT_NAME,
                            ws.state.sid,
                            event_body,
                            persona=persona_name,
                            io_mode=io_mode,
                            source="client",
                        )
                    )
                    continue
                if payload_type == "audio_start":
                    if audio_state is not None:
                        await ws.send_json({"type": "diagnostic", "stage": "asr", "level": "warn", "detail": "audio_already_active"})
                        await ws.send_json({"type": "asr_status", "stage": "cancelled", "reason": "already_active"})
                        continue
                    mime = str(payload.get("mime") or payload.get("mime_type") or "audio/webm").strip() or "audio/webm"
                    audio_state = AudioCaptureState(
                        mime_type=mime,
                        buffer=bytearray(),
                        chunk_count=0,
                        started_at=time.monotonic(),
                    )
                    await ws.send_json({"type": "asr_status", "stage": "recording", "mime": mime, "max_bytes": max_audio_bytes})
                    continue
                if payload_type == "audio_cancel":
                    audio_state = None
                    await ws.send_json({"type": "asr_status", "stage": "cancelled"})
                    continue
                if payload_type == "audio_end":
                    if audio_state is None:
                        await ws.send_json({"type": "diagnostic", "stage": "asr", "level": "warn", "detail": "no_active_audio"})
                        await ws.send_json({"type": "asr_status", "stage": "cancelled", "reason": "no_active_audio"})
                        continue
                    chunk_count = audio_state.chunk_count
                    mime_type = audio_state.mime_type
                    started_at = audio_state.started_at
                    payload_bytes = audio_state.snapshot()
                    audio_state = None
                    byte_count = len(payload_bytes)
                    if byte_count < min_audio_bytes:
                        await ws.send_json({"type": "diagnostic", "stage": "asr", "level": "warn", "detail": "audio_too_short"})
                        await ws.send_json({"type": "asr_status", "stage": "cancelled", "reason": "audio_too_short"})
                        continue
                    await ws.send_json({"type": "asr_status", "stage": "transcribing", "bytes": byte_count, "chunks": chunk_count})
                    backend_name = get_active_backend_name()
                    try:
                        transcription_result = await transcribe_audio(payload_bytes, session_id=sid)
                    except Exception as exc:
                        log.exception("ASR backend %s failed (sid=%s)", backend_name, sid)
                        await ws.send_json({"type": "diagnostic", "stage": "asr", "level": "error", "detail": "transcription_failed"})
                        await ws.send_json({"type": "asr_status", "stage": "cancelled", "reason": "transcription_failed"})
                        continue
                    finally:
                        del payload_bytes
                    transcript_text = (transcription_result.text or "").strip()
                    if not transcript_text:
                        await ws.send_json({"type": "diagnostic", "stage": "asr", "level": "warn", "detail": "empty_transcript"})
                        await ws.send_json({"type": "asr_status", "stage": "complete", "text_present": False})
                        continue
                    processing_ms = int((time.monotonic() - started_at) * 1000)
                    await ws.send_json(
                        {
                            "type": "asr_transcript",
                            "text": transcript_text,
                            "backend": transcription_result.backend,
                            "latency_ms": transcription_result.latency_ms or processing_ms,
                        }
                    )
                    meta = AudioTranscriptionMeta(
                        backend=transcription_result.backend,
                        model=transcription_result.model,
                        ws_chunks=chunk_count,
                        byte_count=byte_count,
                        chunk_count=transcription_result.chunk_count,
                        processing_ms=processing_ms,
                        latency_ms=transcription_result.latency_ms or processing_ms,
                        api_latency_ms=transcription_result.api_latency_ms or processing_ms,
                        mime_type=mime_type,
                        duration_seconds=transcription_result.duration_seconds,
                        cost_usd=transcription_result.cost_usd,
                        retries=transcription_result.retries,
                        source_format=transcription_result.source_format,
                    )
                    await process_user_input(transcript_text, asr_meta=meta)
                    if _ws_is_open(ws):
                        await ws.send_json({"type": "asr_status", "stage": "complete", "text_present": True})
                    continue
                if payload_type == "text" and isinstance(payload, dict):
                    text_payload = payload.get("text")
                    if isinstance(text_payload, str):
                        await process_user_input(text_payload)
                        continue
                if payload_type == "ping":
                    await ws.send_json({"type": "pong"})
                    continue
                await process_user_input(raw_text)
                continue

            if bytes_data is not None:
                if audio_state is None:
                    await ws.send_json({"type": "diagnostic", "stage": "asr", "level": "warn", "detail": "unexpected_binary"})
                    continue
                try:
                    audio_state.append(bytes_data, max_bytes=max_audio_bytes)
                except ValueError:
                    log.warning("ASR audio payload exceeded limit (sid=%s)", sid)
                    await ws.send_json({"type": "diagnostic", "stage": "asr", "level": "error", "detail": "audio_too_large"})
                    audio_state = None
                    await ws.send_json({"type": "asr_status", "stage": "cancelled", "reason": "audio_too_large"})
                continue
    finally:
        SESSION_MEMORIES.pop(sid, None)


def run_ws_smoke() -> str:
    _ = _IS_PROBE("How are you today?")
    return "ws_dialog.py::run_ws_smoke OK"
def _ws_is_open(ws: WebSocket) -> bool:
    try:
        return ws.client_state == WebSocketState.CONNECTED
    except Exception:
        return False
