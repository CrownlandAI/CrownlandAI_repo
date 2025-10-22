from __future__ import annotations

import asyncio
import inspect
import logging
import os
from dataclasses import dataclass
from typing import AsyncIterator, Callable, Iterable, Optional, Sequence

from openai import AsyncOpenAI

from backend.core.ethics import guard_output
from backend.core.prompt_assembly import build_system_message
from backend.core.openai_utils import DEFAULT_CHAT_TEMPERATURE, resolve_chat_temperature
from backend.core.tts import ELEVEN_OUTPUT_FORMAT, realtime_tts_stream_for_persona
from backend.core import embeddings
from scripts import log_session

log = logging.getLogger("crownland.voice_stream")


class VoiceStreamError(RuntimeError):
    """Wrapper for errors occurring during voice streaming."""


Callback = Callable[..., object]


@dataclass
class VoiceStreamCallbacks:
    on_text_start: Optional[Callback] = None
    on_text_delta: Optional[Callback] = None
    on_text_end: Optional[Callback] = None
    on_audio_start: Optional[Callback] = None
    on_audio_end: Optional[Callback] = None
    on_error: Optional[Callback] = None


async def _maybe_call(callback: Optional[Callback], *args) -> None:
    if not callback:
        return
    try:
        result = callback(*args)
        if inspect.isawaitable(result):
            await result  # type: ignore[func-returns-value]
    except Exception:
        log.exception("voice stream callback failed")


class VoiceStreamPipeline:
    """Streams OpenAI chat completions into ElevenLabs realtime audio."""

    def __init__(
        self,
        question: str,
        persona: str,
        *,
        grounding: Optional[Sequence[str]] = None,
        mode: str = "voice",
        session_id: Optional[str] = None,
        bot: str = "thevoice",
        source: str = "voice",
        user_id: Optional[str] = None,
        temperature: float = 0.3,
        callbacks: Optional[VoiceStreamCallbacks] = None,
        chunk_length_schedule: Iterable[int] | None = None,
    ) -> None:
        self.question = (question or "").strip()
        self.persona = (persona or "").strip()
        self.grounding = grounding
        self.mode = (mode or "voice").strip().lower()
        self.session_id = session_id
        self.bot = (bot or "thevoice").strip() or "thevoice"
        self.source = source
        self.user_id = user_id
        self.temperature = temperature
        self._temperature_param: Optional[float] = None
        self._effective_temperature: float = DEFAULT_CHAT_TEMPERATURE
        self.callbacks = callbacks or VoiceStreamCallbacks()
        self.chunk_length_schedule = tuple(chunk_length_schedule) if chunk_length_schedule else None

        self.final_text: str = ""
        self._context: str = ""
        self._text_queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=8)
        self._prepare_prompt()

    def _prepare_prompt(self) -> None:
        if not self.question:
            raise VoiceStreamError("Empty question for voice streaming.")

        try:
            build_context = embeddings.get_context  # type: ignore[attr-defined]
        except AttributeError:
            build_context = None

        context = ""
        retrieved_chunks: list[str] = []
        try:
            if self.grounding:
                if build_context and isinstance(self.grounding, Sequence):
                    context = build_context([str(x) for x in self.grounding if str(x).strip()])
                else:
                    context = "\n\n".join([str(x) for x in self.grounding if str(x).strip()])
            if not context:
                try:
                    retrieved_chunks = embeddings.select_chunks(
                        self.question,
                        self.persona,
                        top_k=6,
                        bot=self.bot,
                    )
                except Exception as exc:
                    log.warning("[voice-stream] select_chunks failed: %s", exc)
                    retrieved_chunks = []
                if retrieved_chunks:
                    if build_context:
                        context = build_context(retrieved_chunks)
                    else:
                        context = "\n\n".join([str(x) for x in retrieved_chunks if str(x).strip()])
        except Exception as exc:
            log.warning("[voice-stream] context build failed: %s", exc)
            context = ""

        self._context = context or ""

        try:
            if self.session_id:
                log_session.log_event(
                    self.bot,
                    self.session_id,
                    {
                        "type": "context_built",
                        "persona": self.persona,
                        "chars": len(self._context),
                        "preview": (self._context or "")[:500],
                    },
                    persona=self.persona,
                    source=self.source,
                    io_mode=self.mode,
                )
                if retrieved_chunks:
                    log_session.log_event(
                        self.bot,
                        self.session_id,
                        {
                            "type": "retrieved_chunks",
                            "persona": self.persona,
                            "count": len(retrieved_chunks),
                            "chunks": retrieved_chunks,
                        },
                        persona=self.persona,
                        source=self.source,
                        io_mode=self.mode,
                    )
        except Exception:
            pass

        self._system_message = build_system_message(self.persona, io_mode=self.mode, bot=self.bot)
        if self._context:
            self._user_prompt = f"{self._context}\n\nAnswer the user’s question directly:\n{self.question}"
        else:
            self._user_prompt = self.question

        self._model = os.getenv("OPENAI_MODEL", "gpt-4o")
        self._temperature_param, self._effective_temperature = resolve_chat_temperature(
            self._model,
            self.temperature,
        )
        if self._temperature_param is None and self.temperature is not None and self._effective_temperature != self.temperature:
            log.debug(
                "[voice-stream] temperature %.2f unsupported for model %s; using %.2f",
                self.temperature,
                self._model,
                self._effective_temperature,
            )

        try:
            if self.session_id:
                log_session.log_event(
                    self.bot,
                    self.session_id,
                    {
                        "type": "llm_call",
                        "stream": True,
                        "model": self._model,
                        "temperature": self._effective_temperature,
                        "persona": self.persona,
                        "system": self._system_message,
                        "user_prompt_preview": self._user_prompt[:2000],
                        "user_prompt": self._user_prompt[:8000],
                        "prompt_chars": len(self._user_prompt),
                    },
                    persona=self.persona,
                    source=self.source,
                    io_mode=self.mode,
                )
        except Exception:
            pass

    async def _openai_stream(self) -> AsyncIterator[str]:
        api_key = os.getenv("OPENAI_API_KEY")
        if not api_key:
            raise VoiceStreamError("OPENAI_API_KEY is missing")

        client = AsyncOpenAI()

        request_kwargs = {
            "model": self._model,
            "max_tokens": 600,
            "messages": [
                {"role": "system", "content": self._system_message},
                {"role": "user", "content": self._user_prompt},
            ],
            "stream": True,
        }
        if self._temperature_param is not None:
            request_kwargs["temperature"] = self._temperature_param

        stream = await client.chat.completions.create(**request_kwargs)

        received = False

        def _iter_content(delta):
            content = getattr(delta, "content", None)
            if not content:
                return []
            if isinstance(content, str):
                return [content]
            items: list[str] = []
            if isinstance(content, (list, tuple)):
                for part in content:
                    if isinstance(part, str) and part:
                        items.append(part)
                    elif hasattr(part, "text"):
                        text = getattr(part, "text", None)
                        if text:
                            items.append(text)
                    elif hasattr(part, "content"):
                        text = getattr(part, "content", None)
                        if text:
                            items.append(text)
            elif hasattr(content, "text"):
                text = getattr(content, "text", None)
                if text:
                    items.append(text)
            return items

        try:
            async for chunk in stream:
                for choice in getattr(chunk, "choices", []) or []:
                    delta = getattr(choice, "delta", None)
                    if not delta:
                        continue

                    for segment in _iter_content(delta):
                        received = True
                        yield segment

                    refusal = getattr(delta, "refusal", None)
                    if refusal:
                        # Convert refusal delta into a readable string
                        if isinstance(refusal, str):
                            if refusal:
                                received = True
                                yield refusal
                        else:
                            reason = getattr(refusal, "reason", None) or getattr(refusal, "content", None)
                            if not reason and hasattr(refusal, "model_dump"):
                                dump = refusal.model_dump() or {}
                                reason = dump.get("reason") or dump.get("content")
                            if reason:
                                received = True
                                yield reason
        finally:
            await stream.close()

        if not received:
            raise VoiceStreamError("OpenAI streaming produced no content")

    async def _produce_text(self) -> None:
        text_parts: list[str] = []
        await _maybe_call(self.callbacks.on_text_start)
        try:
            async for delta in self._openai_stream():
                text_parts.append(delta)
                await self._text_queue.put(delta)
                await _maybe_call(self.callbacks.on_text_delta, delta)
        except Exception:
            raise
        finally:
            await self._text_queue.put(None)
            combined = guard_output("".join(text_parts))
            self.final_text = combined
            await _maybe_call(self.callbacks.on_text_end, combined)

    async def _text_queue_iter(self) -> AsyncIterator[str]:
        while True:
            item = await self._text_queue.get()
            if item is None:
                break
            yield item

    async def stream_audio(self) -> AsyncIterator[bytes]:
        total_audio_bytes = 0
        audio_started = False
        error: Exception | None = None
        producer_task = asyncio.create_task(self._produce_text())

        try:
            async for chunk in realtime_tts_stream_for_persona(
                self._text_queue_iter(),
                self.persona,
                chunk_length_schedule=self.chunk_length_schedule,
            ):
                if not chunk:
                    continue
                if not audio_started:
                    audio_started = True
                    await _maybe_call(self.callbacks.on_audio_start, ELEVEN_OUTPUT_FORMAT)
                total_audio_bytes += len(chunk)
                yield chunk
        except Exception as exc:
            error = exc
            producer_task.cancel()
        finally:
            try:
                await producer_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                error = exc
            await _maybe_call(self.callbacks.on_audio_end, total_audio_bytes)

        if error:
            await _maybe_call(self.callbacks.on_error, error)
            raise VoiceStreamError(str(error)) from error
