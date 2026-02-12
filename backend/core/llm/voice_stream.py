from __future__ import annotations

import asyncio
import inspect
import logging
import os
import time
from dataclasses import dataclass
from typing import Any, AsyncIterator, Callable, Iterable, Optional, Sequence

try:  # optional dependency; degrade gracefully if absent
    from openai import AsyncOpenAI, BadRequestError  # type: ignore
except ImportError:  # pragma: no cover - optional during unit tests
    AsyncOpenAI = None  # type: ignore[assignment]
    BadRequestError = Exception  # type: ignore[assignment]

from backend.core.env import get_env
from backend.core.guards.ethics import guard_output
from .prompt_assembly import build_system_message, build_user_prompt
from backend.core.openai_utils import (
    DEFAULT_CHAT_TEMPERATURE,
    resolve_chat_temperature,
    should_use_responses_api,
    supports_reasoning_effort,
    get_reasoning_effort,
    get_max_completion_tokens,
    completion_token_parameter,
)
from backend.core.tts import ELEVEN_OUTPUT_FORMAT, realtime_tts_stream_for_persona
from backend.core import embeddings
from scripts import log_session
from .web_search import WebSearchDecision, build_web_search_tooling, evaluate_web_search

log = logging.getLogger("crownland.voice_stream")


class VoiceStreamError(RuntimeError):
    """Wrapper for errors occurring during voice streaming."""


class VoiceStreamInterrupted(VoiceStreamError):
    """Raised when a client requests to halt the streaming turn."""


Callback = Callable[..., object]


@dataclass
class VoiceStreamCallbacks:
    on_text_start: Optional[Callback] = None
    on_text_delta: Optional[Callback] = None
    on_text_end: Optional[Callback] = None
    on_audio_start: Optional[Callback] = None
    on_audio_end: Optional[Callback] = None
    on_error: Optional[Callback] = None
    on_research_start: Optional[Callback] = None
    on_research_complete: Optional[Callback] = None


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
        auto_retrieve: bool = True,
        memory_sections: Optional[Sequence[str]] = None,
        turn_index: Optional[int] = None,
        research_mode: str = "inline",
        web_search_decision: WebSearchDecision | None = None,
        prefill_messages: Optional[Sequence[str]] = None,
    ) -> None:
        self.question = (question or "").strip()
        self.persona = (persona or "").strip()
        self.grounding = grounding
        self.memory_sections = tuple(memory_sections) if memory_sections else tuple()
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
        self._auto_retrieve = auto_retrieve
        self._should_interrupt: Optional[Callable[[], bool]] = None
        self.turn_index = turn_index

        self.final_text: str = ""
        self._context: str = ""
        self._text_queue: asyncio.Queue[str | None] = asyncio.Queue(maxsize=8)
        self._prefill_messages: list[str] = []
        self._web_search_decision: WebSearchDecision | None = web_search_decision
        self._research_notice: str | None = None
        self._research_status_label: str | None = None
        self._research_started_at: float | None = None
        self._research_mode: str = (research_mode or "inline").strip().lower()
        self._log_research_events: bool = self._research_mode != "async_placeholder"
        self._skip_llm_stream: bool = False
        self._user_prefill: list[str] = [str(x) for x in prefill_messages or [] if str(x).strip()]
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
        rag_attempted = False
        try:
            if self.grounding:
                if build_context and isinstance(self.grounding, Sequence):
                    context = build_context([str(x) for x in self.grounding if str(x).strip()])
                else:
                    context = "\n\n".join([str(x) for x in self.grounding if str(x).strip()])
            if not context and self._auto_retrieve:
                try:
                    rag_attempted = True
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

        if self.memory_sections:
            memory_context = "\n\n".join([str(x).strip() for x in self.memory_sections if str(x).strip()])
            if memory_context:
                context = f"{memory_context}\n\n{context}" if context else memory_context

        self._context = context or ""

        decision = self._web_search_decision or evaluate_web_search(
            self.question,
            self.persona,
            retrieved_chunks,
            rag_attempted=rag_attempted,
            bot=self.bot,
        )
        self._web_search_decision = decision
        if decision.should_search:
            notice = decision.notice or "I'm researching this and will return with findings in the next response."
            self._research_notice = notice
            self._research_status_label = decision.status_label or notice
            self._prefill_messages = [notice] if notice else []
            if self._research_mode == "async_placeholder":
                self._skip_llm_stream = True
        else:
            self._prefill_messages = []
            self._skip_llm_stream = False

        if self._user_prefill:
            self._prefill_messages.extend(self._user_prefill)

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
        self._user_prompt = build_user_prompt(self.question, context=self._context)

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
        self._use_responses = should_use_responses_api(self._model)
        self._max_completion_tokens = get_max_completion_tokens(self._model)
        self._reasoning_effort = get_reasoning_effort() if (self._use_responses and supports_reasoning_effort(self._model)) else None

        if not self._skip_llm_stream:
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
                            "max_tokens": self._max_completion_tokens,
                            **(
                                {"reasoning_effort": self._reasoning_effort}
                                if self._reasoning_effort
                                else {}
                            ),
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
        api_key = get_env("OPENAI_API_KEY")
        if not api_key:
            raise VoiceStreamError("OPENAI_API_KEY is missing")

        if AsyncOpenAI is None:
            raise VoiceStreamError(
                "openai package is not installed; install `openai>=2.6` or disable realtime streaming."
            )

        client = AsyncOpenAI(api_key=api_key)

        received = False
        decision = self._web_search_decision

        if self._use_responses:
            if not hasattr(client, "responses"):
                raise VoiceStreamError(
                    "openai>=2.6 with Responses API support is required for GPT-5 streaming"
                )

            try:
                async for segment in self._stream_responses_api(client, decision):
                    received = True
                    yield segment
            except BadRequestError as exc:
                message = getattr(exc, "message", str(exc))
                log.warning("[voice-stream] Responses API rejected request (%s); falling back to chat.completions", message)
            except VoiceStreamError:
                raise
            except Exception as exc:
                log.warning("[voice-stream] Responses API failed (%s); falling back to chat.completions", exc)
            else:
                if not received:
                    raise VoiceStreamError("OpenAI streaming produced no content")
                return

        async for segment in self._stream_chat_completions(client, decision):
            received = True
            yield segment

        if not received:
            raise VoiceStreamError("OpenAI streaming produced no content")

    async def _stream_responses_api(self, client: AsyncOpenAI, decision: WebSearchDecision | None) -> AsyncIterator[str]:
        request_kwargs = {
            "model": self._model,
            "input": [
                {"role": "system", "content": [{"type": "input_text", "text": self._system_message}]},
                {"role": "user", "content": [{"type": "input_text", "text": self._user_prompt}]},
            ],
            "max_output_tokens": self._max_completion_tokens,
        }
        if self._reasoning_effort:
            request_kwargs["reasoning"] = {"effort": self._reasoning_effort}
        if self._temperature_param is not None:
            request_kwargs["temperature"] = self._temperature_param
        request_kwargs.update(build_web_search_tooling(decision, include_options=False))

        async with client.responses.stream(**request_kwargs) as stream:
            async for event in stream:
                event_type = getattr(event, "type", "") or ""
                if event_type.endswith(".delta"):
                    delta = getattr(event, "delta", None)
                    if not delta:
                        continue
                    if isinstance(delta, str):
                        segment = delta
                    elif hasattr(delta, "text"):
                        segment = getattr(delta, "text", "") or ""
                    elif hasattr(delta, "content"):
                        segment = getattr(delta, "content", "") or ""
                    elif hasattr(delta, "model_dump"):
                        payload = delta.model_dump() or {}
                        segment = payload.get("text") or payload.get("content") or ""
                    else:
                        segment = str(delta)
                    if segment:
                        yield segment
                elif event_type == "response.error":
                    error_obj = getattr(event, "error", None)
                    message = ""
                    if isinstance(error_obj, str):
                        message = error_obj
                    elif hasattr(error_obj, "message"):
                        message = getattr(error_obj, "message", "") or ""
                    elif hasattr(error_obj, "model_dump"):
                        message = (error_obj.model_dump() or {}).get("message", "")
                    if not message:
                        message = "Unknown error during GPT-5 streaming"
                    raise VoiceStreamError(message)
            try:
                await stream.get_final_response()
            except Exception:
                pass

    async def _stream_chat_completions(self, client: AsyncOpenAI, decision: WebSearchDecision | None) -> AsyncIterator[str]:
        token_param = completion_token_parameter(self._model)
        request_kwargs = {
            "model": self._model,
            "messages": [
                {"role": "system", "content": self._system_message},
                {"role": "user", "content": self._user_prompt},
            ],
            "stream": True,
        }
        request_kwargs[token_param] = self._max_completion_tokens
        if self._temperature_param is not None:
            request_kwargs["temperature"] = self._temperature_param
        # ChatCompletions does not support web search tooling; skip here to avoid 400s.

        stream = await client.chat.completions.create(**request_kwargs)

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
                        yield segment

                    refusal = getattr(delta, "refusal", None)
                    if refusal:
                        if isinstance(refusal, str):
                            if refusal:
                                yield refusal
                        else:
                            reason = getattr(refusal, "reason", None) or getattr(refusal, "content", None)
                            if not reason and hasattr(refusal, "model_dump"):
                                dump = refusal.model_dump() or {}
                                reason = dump.get("reason") or dump.get("content")
                            if reason:
                                yield reason
        finally:
            await stream.close()

    async def _produce_text(self) -> None:
        text_parts: list[str] = []
        await _maybe_call(self.callbacks.on_text_start)
        if self._skip_llm_stream:
            placeholder = self._research_notice or (self._prefill_messages[0] if self._prefill_messages else "")
            self._prefill_messages = []
            if placeholder:
                text_parts.append(placeholder)
                await self._text_queue.put(placeholder)
                await _maybe_call(self.callbacks.on_text_delta, placeholder)
            await self._text_queue.put(None)
            combined = guard_output("".join(text_parts))
            self.final_text = combined
            await _maybe_call(self.callbacks.on_text_end, combined)
            return
        try:
            async for delta in self._openai_stream():
                text_parts.append(delta)
                if self._should_interrupt and self._should_interrupt():
                    raise VoiceStreamInterrupted("interrupted_by_client")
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
        while self._prefill_messages:
            yield self._prefill_messages.pop(0)
        while True:
            item = await self._text_queue.get()
            if item is None:
                break
            yield item

    async def stream_text(self, should_interrupt: Callable[[], bool] | None = None) -> AsyncIterator[str]:
        """Stream text deltas without invoking TTS (text-only mode)."""
        self._should_interrupt = should_interrupt
        error: Exception | None = None
        producer_task = asyncio.create_task(self._produce_text())
        try:
            async for fragment in self._text_queue_iter():
                yield fragment
        except Exception as exc:
            error = exc
            producer_task.cancel()
        finally:
            try:
                await producer_task
            except asyncio.CancelledError:
                pass
            except Exception as exc:
                error = error or exc
            self._should_interrupt = None
        if error:
            if isinstance(error, VoiceStreamInterrupted):
                raise error
            await _maybe_call(self.callbacks.on_error, error)
            raise VoiceStreamError(str(error)) from error

    async def stream_audio(self, should_interrupt: Callable[[], bool] | None = None) -> AsyncIterator[bytes]:
        self._should_interrupt = should_interrupt
        total_audio_bytes = 0
        audio_started = False
        error: Exception | None = None
        decision = self._web_search_decision
        producer_task = asyncio.create_task(self._produce_text())
        research_payload: dict[str, Any] | None = None

        if decision and decision.should_search:
            notice = self._research_notice or decision.notice or ""
            status_label = self._research_status_label or self._research_notice or decision.status_label or ""
            research_payload = {
                "message": notice,
                "label": status_label,
                "reasons": list(decision.reasons),
                "options": decision.options,
            }
            self._research_started_at = time.monotonic()
            if self.session_id and self._log_research_events:
                try:
                    log_session.log_web_research_pending(
                        self.bot,
                        self.session_id,
                        persona=self.persona,
                        reasons=decision.reasons,
                        options=decision.options,
                        question_preview=self.question[:500],
                        persona_notice=notice,
                        status_label=status_label,
                        research_turn=self.turn_index,
                        source=self.source,
                        io_mode=self.mode,
                    )
                except Exception:
                    pass
            await _maybe_call(self.callbacks.on_research_start, research_payload)

        try:
            async for chunk in realtime_tts_stream_for_persona(
                self._text_queue_iter(),
                self.persona,
                chunk_length_schedule=self.chunk_length_schedule,
            ):
                if should_interrupt and should_interrupt():
                    raise VoiceStreamInterrupted("interrupted_by_client")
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
            if decision and decision.should_search and self._log_research_events:
                elapsed = None
                if self._research_started_at is not None:
                    elapsed = max(0, int((time.monotonic() - self._research_started_at) * 1000))
                release_payload = {
                    "duration_ms": elapsed,
                    "success": error is None,
                    "message": (decision.notice or ""),
                }
                if self.session_id:
                    try:
                        log_session.log_web_research_released(
                            self.bot,
                            self.session_id,
                            persona=self.persona,
                            duration_ms=elapsed,
                            success=error is None,
                            response_preview=self.final_text[:240] if self.final_text else "",
                            reasons=decision.reasons,
                            options=decision.options,
                            persona_notice=notice,
                            status_label=status_label,
                            research_turn=self.turn_index,
                            result_age_ms=elapsed,
                            source=self.source,
                            io_mode=self.mode,
                        )
                    except Exception:
                        pass
                await _maybe_call(self.callbacks.on_research_complete, release_payload)
                self._research_started_at = None
            else:
                self._research_started_at = None
            self._should_interrupt = None
            self._prefill_messages = []

        if error:
            if isinstance(error, VoiceStreamInterrupted):
                raise error
            await _maybe_call(self.callbacks.on_error, error)
            raise VoiceStreamError(str(error)) from error
