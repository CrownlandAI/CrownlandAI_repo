from __future__ import annotations

from typing import Any, Callable, Iterable, Optional

from backend.core.fallback import load_fallback
from backend.core.tts import ELEVEN_OUTPUT_FORMAT, generate_tts_audio_for_persona
from backend.core.voice_stream import VoiceStreamCallbacks, VoiceStreamPipeline, VoiceStreamError


async def handle_voice_turn(
    ws,
    *,
    bot_name: str,
    persona: str,
    filtered_text: str,
    grounding: Optional[Iterable[Any]],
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

    if precomputed_text is None and use_streaming and enable_realtime:
        voice_state = {
            "text": "",
            "audio_bytes": 0,
            "audio_started": False,
        }
        audio_buffer = bytearray()

        async def _cb_text_start():
            await ws.send_json({"type": "text_stream_start"})

        async def _cb_text_delta(delta: str):
            if delta:
                await ws.send_json({"type": "text_stream_delta", "delta": delta})

        async def _cb_text_end(text: str):
            voice_state["text"] = text or ""
            await ws.send_json({"type": "text_stream_end"})
            payload = {"type": "response_text", "persona": persona, "text": text}
            await ws.send_json(payload)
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
            voice_state["audio_started"] = True
            await ws.send_json({"type": "audio_stream_start", "codec": codec or ELEVEN_OUTPUT_FORMAT})

        async def _cb_audio_end(total: int):
            voice_state["audio_bytes"] = int(total or 0)
            await ws.send_json({"type": "audio_stream_end", "bytes": voice_state["audio_bytes"]})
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
            await ws.send_json(
                {
                    "type": "diagnostic",
                    "stage": "voice_stream",
                    "level": "error",
                    "detail": str(exc),
                }
            )

        callbacks = VoiceStreamCallbacks(
            on_text_start=_cb_text_start,
            on_text_delta=_cb_text_delta,
            on_text_end=_cb_text_end,
            on_audio_start=_cb_audio_start,
            on_audio_end=_cb_audio_end,
            on_error=_cb_error,
        )

        pipeline = VoiceStreamPipeline(
            filtered_text,
            persona,
            grounding=grounding,
            mode=io_mode,
            session_id=sid,
            bot=bot_name,
            source=source,
            user_id=user_id,
            temperature=temperature,
            callbacks=callbacks,
        )

        try:
            async for chunk in pipeline.stream_audio():
                if chunk:
                    audio_buffer.extend(chunk)
                    await ws.send_bytes(chunk)
        except VoiceStreamError:
            if voice_state["audio_started"]:
                await _maybe_await(
                    log_turn(
                        session_id=sid,
                        input_text=filtered_text,
                        persona=persona,
                        fallback_used=False,
                        audio_bytes=bytes(audio_buffer) if audio_buffer else None,
                        user_id=user_id,
                    )
                )
                return voice_state.get("text") or ""
            # fall through to legacy path below if realtime failed before streaming audio
        else:
            await _maybe_await(
                log_turn(
                    session_id=sid,
                    input_text=filtered_text,
                    persona=persona,
                    fallback_used=False,
                    audio_bytes=bytes(audio_buffer) if audio_buffer else None,
                    user_id=user_id,
                )
            )
            return voice_state.get("text") or ""

    # Legacy / fallback path
    if precomputed_text is not None:
        text_response = precomputed_text
    else:
        try:
            text_response = generate_response_fn(
                filtered_text,
                persona,
                grounding=grounding,
                mode=io_mode,
                session_id=sid,
                bot=bot_name,
            )
        except Exception:
            # Mirror historical behaviour: echo the user input on failure.
            text_response = filtered_text

    if isinstance(text_response, dict):
        await ws.send_json(text_response)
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
            )
        )
        return None

    payload = {"type": "response_text", "persona": persona, "text": text_response}
    await ws.send_json(payload)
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

    audio_blob = generate_tts_audio_for_persona(text_response, persona)
    used_fallback = False
    if audio_blob:
        await ws.send_bytes(audio_blob)
    else:
        await ws.send_json(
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
            await ws.send_bytes(fallback_audio)
        else:
            await ws.send_json(
                {
                    "type": "diagnostic",
                    "stage": "tts",
                    "level": "error",
                    "detail": "no_fallback_audio",
                    "persona": persona,
                }
            )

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

    await _maybe_await(
        log_turn(
            session_id=sid,
            input_text=filtered_text,
            persona=persona,
            fallback_used=used_fallback,
            audio_bytes=audio_blob if audio_blob else None,
            user_id=user_id,
        )
    )
    return text_response
