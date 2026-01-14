from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Any, Callable, Iterable, List, Optional

import logging
from starlette.websockets import WebSocketState

from backend.core import metrics as core_metrics
from backend.core.fallback import load_fallback
from backend.core.tts import ELEVEN_OUTPUT_FORMAT, async_generate_tts_audio_for_persona
from backend.core.llm.voice_stream import (
    VoiceStreamCallbacks,
    VoiceStreamPipeline,
    VoiceStreamError,
    VoiceStreamInterrupted,
)
from backend.core.llm.web_search import WebSearchDecision

log = logging.getLogger("crownland.voice_stream_handler")


def _ws_can_send(ws) -> bool:
    state = getattr(ws, "application_state", None)
    return state in {WebSocketState.CONNECTED, WebSocketState.CONNECTING}


async def _safe_ws_send_json(ws, payload: Any) -> bool:
    if not _ws_can_send(ws):
        return False
    try:
        await ws.send_json(payload)
        return True
    except RuntimeError as exc:
        log.debug("WS json send skipped after close: %s", exc)
        return False
    except Exception:
        log.exception("WS json send failed")
        return False


async def _safe_ws_send_bytes(ws, payload: bytes) -> bool:
    if not _ws_can_send(ws):
        return False
    try:
        await ws.send_bytes(payload)
        return True
    except RuntimeError as exc:
        log.debug("WS bytes send skipped after close: %s", exc)
        return False
    except Exception:
        log.exception("WS bytes send failed")
        return False


@dataclass
class VoiceTurnTelemetry:
    streaming: bool = False
    llm_latency_ms: Optional[int] = None
    tts_latency_ms: Optional[int] = None
    first_text_delta_ms: Optional[int] = None
    audio_bytes: int = 0
    fallback_used: bool = False
    _llm_started_at: Optional[float] = None
    _tts_started_at: Optional[float] = None


async def handle_voice_turn(
    ws,
    *,
    bot_name: str,
    persona: str,
    filtered_text: str,
    grounding: Optional[Iterable[Any]],
    memory_sections: Optional[List[str]],
    io_mode: str,
    sid: str,
    user_id: Optional[str],
    source: str,
    log_session,
    log_turn: Callable[..., Any],
    generate_response_fn: Callable[..., Any],
    use_streaming: bool,
    enable_realtime: bool,
    temperature: float = 0.3,
    precomputed_text: Optional[str] = None,
    should_interrupt: Optional[Callable[[], bool]] = None,
    telemetry: Optional[VoiceTurnTelemetry] = None,
    force_text_only: bool = False,
    auto_retrieve: bool = True,
    turn_index: Optional[int] = None,
    research_mode: str = "inline",
    research_decision: Optional[WebSearchDecision] = None,
    prefill_messages: Optional[List[str]] = None,
) -> Optional[str]:
    """
    Shared realtime voice handling for persona WebSockets.

    Parameters mirror the historical logic from `thevoice` so additional bots
    can adopt the same streaming path without duplicating code.
    """

    async def _maybe_await(value):
        if hasattr(value, "__await__"):
            return await value
        return value

    metrics = telemetry if telemetry is not None else VoiceTurnTelemetry()
    text_only = force_text_only or (io_mode or "").strip().lower().startswith("text")

    if precomputed_text is None and use_streaming and (enable_realtime or text_only):
        voice_state = {
            "text": "",
            "audio_bytes": 0,
            "audio_started": False,
        }
        audio_buffer = bytearray()

        metrics.streaming = True

        async def _cb_text_start():
            metrics._llm_started_at = time.perf_counter()
            await _safe_ws_send_json(ws, {"type": "text_stream_start"})

        async def _cb_text_delta(delta: str):
            if delta:
                if metrics.first_text_delta_ms is None and metrics._llm_started_at is not None:
                    metrics.first_text_delta_ms = int((time.perf_counter() - metrics._llm_started_at) * 1000)
                await _safe_ws_send_json(ws, {"type": "text_stream_delta", "delta": delta})

        async def _cb_text_end(text: str):
            voice_state["text"] = text or ""
            if metrics.llm_latency_ms is None and metrics._llm_started_at is not None:
                metrics.llm_latency_ms = int((time.perf_counter() - metrics._llm_started_at) * 1000)
            await _safe_ws_send_json(ws, {"type": "text_stream_end"})
            payload = {"type": "response_text", "persona": persona, "text": text}
            await _safe_ws_send_json(ws, payload)
            await _maybe_await(
                log_session.log_bot_response(
                    bot_name,
                    sid,
                    {"format": "text", "data": payload},
                    source=source,
                    user_id=user_id,
                    persona=persona,
                    io_mode=io_mode,
                )
            )

        async def _cb_audio_start(codec: str):
            if text_only:
                return
            metrics._tts_started_at = time.perf_counter()
            voice_state["audio_started"] = True
            await _safe_ws_send_json(ws, {"type": "audio_stream_start", "codec": codec or ELEVEN_OUTPUT_FORMAT})

        async def _cb_audio_end(total: int):
            if text_only:
                return
            voice_state["audio_bytes"] = int(total or 0)
            metrics.audio_bytes = voice_state["audio_bytes"]
            if metrics.tts_latency_ms is None and metrics._tts_started_at is not None:
                metrics.tts_latency_ms = int((time.perf_counter() - metrics._tts_started_at) * 1000)
            await _safe_ws_send_json(ws, {"type": "audio_stream_end", "bytes": voice_state["audio_bytes"]})
            await _maybe_await(
                log_session.log_event(
                    bot_name,
                    sid,
                    {
                        "name": "bot_audio",
                        "content_type": "audio",
                        "bytes": voice_state["audio_bytes"],
                        "realtime": True,
                    },
                    persona=persona,
                    io_mode=io_mode,
                    source=source,
                )
            )

        async def _cb_error(exc: Exception):
            await _safe_ws_send_json(
                ws,
                {
                    "type": "diagnostic",
                    "stage": "voice_stream",
                    "level": "error",
                    "detail": str(exc),
                }
            )

        async def _cb_research_start(payload: Optional[dict]):
            data = payload or {}
            label = (data.get("label") or data.get("message") or "").strip()
            if not label:
                label = "Researching current information…"
            notice = (data.get("message") or "").strip() or label
            await _safe_ws_send_json(
                ws,
                {
                    "type": "web_research",
                    "state": "pending",
                    "message": notice,
                    "label": label,
                    "reasons": data.get("reasons") or [],
                }
            )

        async def _cb_research_complete(payload: Optional[dict]):
            data = payload or {}
            await _safe_ws_send_json(
                ws,
                {
                    "type": "web_research",
                    "state": "complete" if data.get("success", True) else "error",
                    "duration_ms": data.get("duration_ms"),
                    "success": data.get("success", True),
                }
            )

        callbacks = VoiceStreamCallbacks(
            on_text_start=_cb_text_start,
            on_text_delta=_cb_text_delta,
            on_text_end=_cb_text_end,
            on_audio_start=None if text_only else _cb_audio_start,
            on_audio_end=None if text_only else _cb_audio_end,
            on_error=_cb_error,
            on_research_start=_cb_research_start,
            on_research_complete=_cb_research_complete,
        )

    # enforce async placeholder when research is requested to avoid sending web_search_options to chat.completions
    if research_decision and research_decision.should_search:
        research_mode = "async_placeholder"

    pipeline = VoiceStreamPipeline(
        filtered_text,
        persona,
        grounding=grounding,
        memory_sections=memory_sections,
        mode="text" if text_only else io_mode,
        session_id=sid,
        bot=bot_name,
        source=source,
        user_id=user_id,
        temperature=temperature,
        callbacks=callbacks,
        auto_retrieve=auto_retrieve,
        turn_index=turn_index,
        research_mode=research_mode,
        web_search_decision=research_decision,
        prefill_messages=prefill_messages,
    )

    try:
        if text_only:
            async for _ in pipeline.stream_text(should_interrupt):
                pass  # callbacks already handled emitting deltas
            if metrics.tts_latency_ms is None:
                metrics.tts_latency_ms = 0
        else:
            async for chunk in pipeline.stream_audio(should_interrupt):
                if chunk:
                    audio_buffer.extend(chunk)
                    await _safe_ws_send_bytes(ws, chunk)
    except VoiceStreamInterrupted:
        await _maybe_await(
            log_session.log_event(
                bot_name,
                sid,
                {"type": "interrupt", "origin": "client", "source": source, "reason": "stream_cancelled"},
                persona=persona,
                io_mode=io_mode,
            )
        )
        metrics.audio_bytes = len(audio_buffer)
        return voice_state.get("text") or ""
    except VoiceStreamError:
        if voice_state["audio_started"]:
            metrics.audio_bytes = len(audio_buffer) or voice_state.get("audio_bytes", 0)
            await _maybe_await(
                log_turn(
                    session_id=sid,
                    input_text=filtered_text,
                    persona=persona,
                    fallback_used=False,
                    audio_bytes=bytes(audio_buffer) if audio_buffer else None,
                    user_id=user_id,
                    bot=bot_name,
                )
            )
            return voice_state.get("text") or ""
        # fall through to legacy path below if realtime failed before streaming audio
    else:
        metrics.audio_bytes = len(audio_buffer) or voice_state.get("audio_bytes", 0)
        await _maybe_await(
            log_turn(
                session_id=sid,
                input_text=filtered_text,
                persona=persona,
                fallback_used=False,
                audio_bytes=bytes(audio_buffer) if audio_buffer else None,
                user_id=user_id,
                bot=bot_name,
            )
        )
        return voice_state.get("text") or ""

    # Legacy / fallback path
    if precomputed_text is not None:
        text_response = precomputed_text
        if metrics.llm_latency_ms is None:
            metrics.llm_latency_ms = 0
    else:
        try:
            llm_started = time.perf_counter()
            combined_grounding: List[str] = []
            if grounding:
                combined_grounding.extend([str(x) for x in grounding if str(x).strip()])
            if memory_sections:
                combined_grounding.extend([str(x) for x in memory_sections if str(x).strip()])
            grounding_payload = combined_grounding if combined_grounding else None
            text_response = await asyncio.to_thread(
                generate_response_fn,
                filtered_text,
                persona,
                grounding=grounding_payload,
                mode=io_mode,
                session_id=sid,
                bot=bot_name,
            )
            if metrics.llm_latency_ms is None:
                metrics.llm_latency_ms = int((time.perf_counter() - llm_started) * 1000)
        except Exception:
            # Mirror historical behaviour: echo the user input on failure.
            text_response = filtered_text

    if isinstance(text_response, dict):
        await _safe_ws_send_json(ws, text_response)
        payload = {"format": text_response.get("format"), "data": text_response.get("data")}
        await _maybe_await(
            log_session.log_bot_response(
                bot_name,
                sid,
                text_response if text_response.get("format") else payload,
                source=source,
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
                bot=bot_name,
            )
        )
        metrics.tts_latency_ms = 0
        metrics.audio_bytes = 0
        metrics.fallback_used = False
        return None

    payload = {"type": "response_text", "persona": persona, "text": text_response}
    await _safe_ws_send_json(ws, payload)
    await _maybe_await(
        log_session.log_bot_response(
            bot_name,
            sid,
            {"format": "text", "data": payload},
            source=source,
            user_id=user_id,
            persona=persona,
            io_mode=io_mode,
        )
    )

    if text_only:
        metrics.tts_latency_ms = 0
        metrics.audio_bytes = 0
        metrics.fallback_used = False
        await _maybe_await(
            log_turn(
                session_id=sid,
                input_text=filtered_text,
                persona=persona,
                fallback_used=False,
                audio_bytes=None,
                user_id=user_id,
                bot=bot_name,
            )
        )
        return text_response

    tts_started = time.perf_counter()
    audio_blob = await async_generate_tts_audio_for_persona(text_response, persona)
    if metrics.tts_latency_ms is None:
        metrics.tts_latency_ms = int((time.perf_counter() - tts_started) * 1000)
    used_fallback = False
    if audio_blob:
        await _safe_ws_send_bytes(ws, audio_blob)
    else:
        await _safe_ws_send_json(
            ws,
            {
                "type": "diagnostic",
                "stage": "tts",
                "level": "error",
                "detail": "no_audio_from_tts",
                "persona": persona,
                }
            )
        fallback_audio = load_fallback(persona)
        if fallback_audio:
            used_fallback = True
            audio_blob = fallback_audio
            await _safe_ws_send_bytes(ws, fallback_audio)
        else:
            await _safe_ws_send_json(
                ws,
                {
                    "type": "diagnostic",
                    "stage": "tts",
                    "level": "error",
                    "detail": "no_fallback_audio",
                    "persona": persona,
                }
            )

    if used_fallback:
        await _maybe_await(
            log_session.log_event(
                bot_name,
                sid,
                {
                    "name": "tts_fallback",
                    "latency_ms": metrics.tts_latency_ms,
                    "bytes": len(audio_blob) if audio_blob else 0,
                },
                persona=persona,
                io_mode=io_mode,
                source=source,
            )
        )
        try:
            core_metrics.increment_tts_fallback(source=source, persona=persona)
        except Exception:
            pass

    await _maybe_await(
        log_session.log_event(
            bot_name,
            sid,
            {
                "name": "bot_audio",
                "content_type": "audio" if audio_blob else "fallback",
                "bytes": len(audio_blob) if audio_blob else 0,
            },
            persona=persona,
            io_mode=io_mode,
            source=source,
        )
    )

    metrics.audio_bytes = len(audio_blob) if audio_blob else 0
    metrics.fallback_used = used_fallback

    await _maybe_await(
        log_turn(
            session_id=sid,
            input_text=filtered_text,
            persona=persona,
            fallback_used=used_fallback,
            audio_bytes=audio_blob if audio_blob else None,
            user_id=user_id,
            bot=bot_name,
        )
    )
    return text_response
