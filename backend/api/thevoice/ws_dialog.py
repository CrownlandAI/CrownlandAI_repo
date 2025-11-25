# backend/api/thevoice/ws_dialog.py
# WebSocket-Dialog – persona-aware, grounding-aware, Anti-Probe (V5),
# Sun (Text-Only), TEXT_ONLY zur Laufzeit, konsistentes Text-Logging.

from __future__ import annotations

import asyncio
import inspect
import json
import logging
import os
import re
import time
import uuid
from dataclasses import dataclass
from typing import Optional, List, Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from starlette.websockets import WebSocketState

from backend.core.asr import get_active_backend_name, transcribe_audio
from backend.core.persona import persona_manager
from backend.core.persona import session as session_state
from backend.core import embeddings
from backend.core import metrics as core_metrics
from backend.core.llm.response import generate_sun_article, generate_response
from backend.core.llm.web_search import WebSearchDecision, evaluate_web_search
from backend.core.llm.prompt_assembly import build_system_message
from backend.core.llm import research_queue
from backend.core.openai_utils import (
    get_max_completion_tokens,
    get_reasoning_effort,
    resolve_chat_temperature,
    should_use_responses_api,
)
from backend.core.memory import log_turn
from backend.core.session_memory import SessionMemory, build_memory_sections
from backend.core.guards.ethics import embedding_guard
from backend.api.voice_stream_handler import VoiceTurnTelemetry, handle_voice_turn
from backend.api.dialog_common import BotDialogCommon
from scripts import log_session

ws_router_dialog = APIRouter()
BOT_NAME = "thevoice"
log = logging.getLogger("crownland.dialog")
COMMONS = BotDialogCommon(BOT_NAME, logger=log)

try:
    from backend.core.chunking import anti_austrix_parser
except Exception:  # pragma: no cover - optional import
    anti_austrix_parser = None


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
    ws.state.turn_index = 0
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
        ws.state.turn_index = getattr(ws.state, "turn_index", 0) + 1
        turn_index = ws.state.turn_index

        latency_breakdown: Dict[str, Optional[int]] = {}

        guard_started = time.perf_counter()
        guard_result = embedding_guard(user_input, bot=BOT_NAME)
        guard_latency_ms = int((time.perf_counter() - guard_started) * 1000)
        latency_breakdown["guard"] = guard_latency_ms
        filtered_candidate = guard_result.text
        if guard_result.is_empty:
            safe_text = (user_input or '').strip().replace("\r", " ").replace("\n", " ")
            filtered_text = safe_text[:500]
        else:
            filtered_text = filtered_candidate

        try:
            info = persona_manager.current(ws.state.sid, bot=BOT_NAME)
        except Exception:
            info = None

        persona = getattr(info, "name", "neutral")
        io_mode = getattr(info, "io_mode", "voice")

        research_sections: List[str] = []
        try:
            ready_research = await research_queue.consume_ready_result(ws.state.sid)
        except Exception:
            ready_research = None
        if ready_research:
            if _ws_is_open(ws):
                try:
                    await ws.send_json(
                        {
                            "type": "web_research",
                            "state": "ready",
                            "message": ready_research.notice
                            or ready_research.status_label
                            or "Research finished; findings will be used in this answer.",
                            "tool_call_id": ready_research.tool_call_id,
                        }
                    )
                except Exception:
                    pass
            if ready_research.text:
                research_sections.append(f"Web research result:\n{ready_research.text}")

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

        await COMMONS.log_user_prompt(
            ws.state.sid,
            filtered_text,
            persona=persona,
            io_mode=io_mode,
            user_id=user_id,
            source="ws",
        )

        try:
            await COMMONS.log_guard_event(
                ws.state.sid,
                guard_result,
                persona=persona,
                io_mode=io_mode,
                user_id=user_id,
                source="ws",
                extra={"latency_ms": guard_latency_ms},
            )
        except Exception:
            pass

        handled_probe, _intent = await COMMONS.handle_probe(
            ws,
            sid=ws.state.sid,
            guard_result=guard_result,
            filtered_text=filtered_text,
            persona=persona,
            io_mode=io_mode,
            user_id=user_id,
            source="ws",
            allow_sun_article=True,
        )
        if handled_probe:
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
        if research_sections:
            # Prefer the freshest research context at the top of the stack
            memory_sections = research_sections + memory_sections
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

        research_decision = None
        research_mode = "inline"
        try:
            research_decision = evaluate_web_search(
                filtered_text,
                persona,
                chunks,
                rag_attempted=rag_attempted,
                bot=BOT_NAME,
            )
        except Exception as exc:
            log.warning("[dialog] web search evaluation failed: %s", exc)
            research_decision = None

        if research_decision and research_decision.should_search:
            base_notice = research_decision.notice or "I'll research this and include the findings in the next response."
            if "next" not in base_notice.lower():
                base_notice = f"{base_notice.rstrip('.')}. I will add the findings in the next response."
            research_decision.notice = base_notice
            research_decision.status_label = research_decision.status_label or base_notice
            research_mode = "async_placeholder"
            try:
                async def _notify_research_done(result):
                    if not _ws_is_open(ws):
                        return
                    try:
                        await ws.send_json(
                            {
                                "type": "web_research",
                                "state": "complete" if result.success else "error",
                                "message": result.notice or result.status_label or "Research finished.",
                                "tool_call_id": result.tool_call_id,
                                "result_age_ms": result.result_age_ms,
                            }
                        )
                    except Exception:
                        pass
                    if result.success and result.text:
                        async def _auto_answer() -> None:
                            if not _ws_is_open(ws):
                                return
                            try:
                                log_session.log_event(
                                    BOT_NAME,
                                    ws.state.sid,
                                    {
                                        "type": "web_research_result",
                                        "persona": persona,
                                        "text": result.text,
                                        "reasons": result.reasons,
                                        "options": result.options,
                                        "tool_call_id": result.tool_call_id,
                                    },
                                    persona=persona,
                                    source="ws",
                                    io_mode=io_mode,
                                )
                                log_session.log_bot_response(
                                    BOT_NAME,
                                    ws.state.sid,
                                    {
                                        "format": "text",
                                        "data": {
                                            "type": "response_text",
                                            "persona": persona,
                                            "text": f"Web research result:\n{result.text}",
                                        },
                                    },
                                    persona=persona,
                                    source="ws",
                                    io_mode=io_mode,
                                )
                            except Exception:
                                pass
                            # Re-use session memory + grounding when streaming the automatic answer.
                            mem_sections = [f"Web research result:\n{result.text}"]
                            try:
                                extra_mem = build_memory_sections(memory, persona, recent_limit=2)
                                if extra_mem:
                                    mem_sections.extend(extra_mem)
                            except Exception:
                                pass
                            question_text = result.question or filtered_text
                            try:
                                ws.state.interrupt_requested = False
                                await ws.send_json({"type": "interrupt"})
                            except Exception:
                                pass
                            try:
                                ws.state.turn_index = getattr(ws.state, "turn_index", 0) + 1
                                turn_idx = ws.state.turn_index
                            except Exception:
                                turn_idx = None
                            try:
                                telemetry = VoiceTurnTelemetry()
                                await handle_voice_turn(
                                    ws,
                                    bot_name=BOT_NAME,
                                    persona=persona,
                                    filtered_text=question_text,
                                    grounding=grounding_payload,
                                    memory_sections=mem_sections,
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
                                    precomputed_text=None,
                                    should_interrupt=lambda: getattr(ws.state, "interrupt_requested", False),
                                    telemetry=telemetry,
                                    force_text_only=text_only_mode,
                                    auto_retrieve=True,
                                    turn_index=turn_idx,
                                    research_mode="inline",
                                    research_decision=WebSearchDecision(should_search=False),
                                )
                                try:
                                    # drop ready result after successful auto-answer to avoid duplicate reuse
                                    await research_queue.consume_ready_result(ws.state.sid)
                                except Exception:
                                    pass
                            except Exception as exc:
                                log.warning("[dialog] auto answer after research failed: %s", exc)

                        asyncio.create_task(_auto_answer())

                system_message = build_system_message(persona, io_mode=io_mode, bot=BOT_NAME)
                user_prompt = (
                    f"{full_context}\n\nAnswer the user’s question directly:\n{filtered_text}"
                    if full_context
                    else filtered_text
                )
                base_model_name = os.getenv("OPENAI_MODEL", "gpt-4o")
                research_model_name = os.getenv("OPENAI_RESEARCH_MODEL", "").strip() or "gpt-5.1"
                model_name = research_model_name if research_model_name else base_model_name
                reasoning_effort = get_reasoning_effort() if should_use_responses_api(model_name) else None
                await research_queue.enqueue_research(
                    session_id=ws.state.sid,
                    persona=persona,
                    bot=BOT_NAME,
                    question=filtered_text,
                    system_message=system_message,
                    user_prompt=user_prompt,
                    decision=research_decision,
                    model=model_name,
                    temperature=0.3,
                    max_tokens=get_max_completion_tokens(model_name),
                    reasoning_effort=reasoning_effort,
                    turn_index=turn_index,
                    source="ws",
                    io_mode=io_mode,
                    on_complete=_notify_research_done,
                )
            except Exception as exc:
                log.warning("[dialog] enqueue research failed; falling back to inline answer (%s)", exc)
                research_mode = "inline"
                research_decision = None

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
            turn_index=turn_index,
            research_mode=research_mode,
            research_decision=research_decision if research_decision and research_decision.should_search else None,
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
                        info = persona_manager.current(ws.state.sid, bot=BOT_NAME)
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
                    try:
                        await research_queue.cancel_for_session(ws.state.sid)
                    except Exception:
                        pass
                    continue
                if payload_type == "client_event":
                    event_name = str(payload.get("event") or "").strip() or "client_event"
                    payload_data = payload.get("payload") if isinstance(payload.get("payload"), dict) else {}
                    try:
                        info = persona_manager.current(ws.state.sid, bot=BOT_NAME)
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
        try:
            await research_queue.cancel_for_session(sid)
        except Exception:
            pass
        SESSION_MEMORIES.pop(sid, None)


def run_ws_smoke() -> str:
    _ = embedding_guard("How are you today?", bot=BOT_NAME)
    return "ws_dialog.py::run_ws_smoke OK"

def _ws_is_open(ws: WebSocket) -> bool:
    try:
        return ws.client_state == WebSocketState.CONNECTED
    except Exception:
        return False
