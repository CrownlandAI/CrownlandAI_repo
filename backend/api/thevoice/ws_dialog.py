# backend/api/thevoice/ws_dialog.py
# WebSocket-Dialog – persona-aware, grounding-aware, Anti-Probe (V5),
# Sun (Text-Only), TEXT_ONLY zur Laufzeit, konsistentes Text-Logging.

from __future__ import annotations

import importlib
import inspect
import json
import logging
import os
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Callable, Optional, List, Deque, Dict

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.asr import get_active_backend_name, transcribe_audio
from backend.core.persona_manager import persona_manager
from backend.core import state as session_state
from backend.core import embeddings, refusals
from backend.core.response import generate_sun_article, generate_response
from backend.core.memory import log_turn
from backend.core.ethics import embedding_guard
from backend.api.voice_stream_handler import handle_voice_turn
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

SESSION_MEMORIES: Dict[str, "SessionMemory"] = {}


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


def _shorten(text: str, limit: int = 160) -> str:
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    return t[: limit - 1].rstrip() + "…"


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _persona_label(name: str) -> str:
    label = (name or "assistant").strip()
    return label if label else "assistant"


def _first_sentence(text: str, limit: int = 160) -> str:
    match = re.search(r"(.+?[.!?])(\s|$)", text)
    snippet = match.group(1) if match else text
    return _shorten(snippet, limit)


@dataclass
class TurnSnippet:
    user: str
    bot: str


class SessionMemory:
    """Rolling conversation memory with lightweight summaries."""

    def __init__(self, *, max_turns: int = 5, max_summaries: int = 5) -> None:
        self._turns: Deque[TurnSnippet] = deque(maxlen=max_turns)
        self._summaries: Deque[str] = deque(maxlen=max_summaries)

    def add_turn(self, user_text: str, bot_text: str) -> None:
        user_norm = _normalize_text(user_text)
        bot_norm = _normalize_text(bot_text)
        if not user_norm or not bot_norm:
            return
        self._turns.append(TurnSnippet(user=user_norm, bot=bot_norm))
        summary_line = f"{_shorten(user_norm, 80)} → {_first_sentence(bot_norm, 160)}"
        self._summaries.append(summary_line)

    def summary_text(self) -> str:
        if not self._summaries:
            return ""
        return "\n".join(f"- {line}" for line in self._summaries)

    def format_recent_dialogue(self, persona: str, limit: int = 2) -> str:
        if not self._turns:
            return ""
        persona_name = _persona_label(persona)
        selected = list(self._turns)[-max(1, limit):]
        lines: List[str] = []
        for turn in selected:
            lines.append(f"User: {turn.user}")
            lines.append(f"{persona_name}: {turn.bot}")
        return "\n".join(lines)

    def build_augmented_prompt(self, prompt: str, persona: str, recent_limit: int = 2) -> str:
        sections: List[str] = []
        main = (prompt or "").strip()
        if main:
            sections.append(main)
        summary = self.summary_text()
        if summary:
            sections.append("Conversation summary:\n" + summary)
        recent = self.format_recent_dialogue(persona, recent_limit)
        if recent:
            sections.append("Recent dialogue:\n" + recent)
        return "\n\n".join(sections)

    def resolve_meta(self, kind: str, persona: str) -> Optional[str]:
        if not self._turns:
            return None
        latest = self._turns[-1]
        if kind == "topic_recap":
            summary = self._summaries[-1] if self._summaries else ""
            if summary:
                return f"We were discussing: {summary}"
            return f"You asked \"{latest.user}\" and I answered: {latest.bot}"
        if kind == "who_pronoun":
            return f"You asked \"{latest.user}\" and I responded: {latest.bot}"
        return None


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

        filtered_text = embedding_guard(user_input)
        if not isinstance(filtered_text, str) or not filtered_text.strip():
            safe_text = (user_input or '').strip().replace("\r", " ").replace("\n", " ")
            filtered_text = safe_text[:500]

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
                article = refusals.sun_refusal_article(filtered_text)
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

            refusal_text = refusals.friendly_refusal_text(persona)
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

        await ws.send_json({"type": "interrupt"})

        meta_kind = _detect_meta_request(filtered_text)
        precomputed_response: Optional[str] = None
        if meta_kind:
            precomputed_response = memory.resolve_meta(meta_kind, persona)

        chunks: List[str] = []
        context_block = ""
        full_context = ""

        if precomputed_response is None:
            augmented_query = memory.build_augmented_prompt(filtered_text, persona)
            chunks = embeddings.select_chunks(augmented_query, persona)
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
            summary = memory.summary_text()
            if summary and context_block:
                full_context = f"{summary}\n\n{context_block}"
            elif summary:
                full_context = summary
            else:
                full_context = context_block
        else:
            full_context = memory.summary_text()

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

        if precomputed_response is not None:
            if text_only_override:
                payload = {"type": "response_text", "persona": persona, "text": precomputed_response}
                await ws.send_json(payload)
                await _maybe_await(
                    log_session.log_bot_response(
                        BOT_NAME,
                        ws.state.sid,
                        {"format": "text", "data": payload},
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
                memory.add_turn(filtered_text, precomputed_response)
            else:
                bot_text = await handle_voice_turn(
                    ws,
                    bot_name=BOT_NAME,
                    persona=persona,
                    filtered_text=filtered_text,
                    grounding=None,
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
                )
                if bot_text:
                    memory.add_turn(filtered_text, bot_text)
            return

        if text_only_override:
            try:
                text_response = generate_response(
                    filtered_text,
                    persona,
                    grounding=chunks,
                    mode=io_mode,
                    session_id=ws.state.sid,
                    bot=BOT_NAME,
                )
            except Exception as gen_err:
                log.warning("[NLG] failing (%s) -> echo", gen_err)
                text_response = filtered_text

            stored_text: Optional[str] = None
            if isinstance(text_response, dict):
                await ws.send_json(text_response)
                payload = {"format": text_response.get("format"), "data": text_response.get("data")}
                await _maybe_await(
                    log_session.log_bot_response(
                        BOT_NAME,
                        ws.state.sid,
                        text_response if text_response.get("format") else payload,
                        source="ws",
                        user_id=user_id,
                        persona=persona,
                        io_mode=io_mode,
                    )
                )
            else:
                stored_text = str(text_response)
                payload = {"type": "response_text", "persona": persona, "text": stored_text}
                await ws.send_json(payload)
                await _maybe_await(
                    log_session.log_bot_response(
                        BOT_NAME,
                        ws.state.sid,
                        {"format": "text", "data": payload},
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
            if stored_text:
                memory.add_turn(filtered_text, stored_text)
            return

        bot_text = await handle_voice_turn(
            ws,
            bot_name=BOT_NAME,
            persona=persona,
            filtered_text=filtered_text,
            grounding=chunks,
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
        )
        if bot_text:
            memory.add_turn(filtered_text, bot_text)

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
