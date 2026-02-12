from __future__ import annotations

import asyncio
import logging
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Dict, Optional

try:  # optional dependency for offline tests
    from openai import AsyncOpenAI  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    AsyncOpenAI = None  # type: ignore[assignment]

from backend.core.env import get_env
from backend.core.guards.ethics import guard_output
from backend.core.openai_utils import (
    completion_token_parameter,
    get_max_completion_tokens,
    resolve_chat_temperature,
    should_use_responses_api,
    supports_reasoning_effort,
)
from backend.core.llm.web_search import WebSearchDecision, build_web_search_tooling
from .response import _collect_output_text

log = logging.getLogger("crownland.research_queue")


@dataclass
class ResearchResult:
    job_id: str
    session_id: str
    persona: str
    bot: str
    question: Optional[str]
    text: Optional[str]
    success: bool
    error: Optional[str]
    reasons: list[str] = field(default_factory=list)
    options: Dict[str, Any] = field(default_factory=dict)
    notice: Optional[str] = None
    status_label: Optional[str] = None
    created_at: float = field(default_factory=time.monotonic)
    started_at: Optional[float] = None
    completed_at: Optional[float] = None
    turn_index: Optional[int] = None
    tool_call_id: Optional[str] = None

    @property
    def duration_ms(self) -> Optional[int]:
        if self.started_at is None or self.completed_at is None:
            return None
        return max(0, int((self.completed_at - self.started_at) * 1000))

    @property
    def result_age_ms(self) -> Optional[int]:
        # identical to duration for now; kept for telemetry clarity
        return self.duration_ms


@dataclass
class _ResearchJob:
    job_id: str
    session_id: str
    persona: str
    bot: str
    question: Optional[str]
    system_message: str
    user_prompt: str
    model: str
    send_temperature: Optional[float]
    max_tokens: int
    reasoning_effort: Optional[str]
    reasons: list[str]
    options: Dict[str, Any]
    notice: Optional[str]
    status_label: Optional[str]
    turn_index: Optional[int]
    tool_call_id: Optional[str]
    source: Optional[str]
    io_mode: Optional[str]
    on_complete: Optional[Callable[[ResearchResult], Awaitable[None] | None]]
    task: Optional[asyncio.Task] = None
    created_at: float = field(default_factory=time.monotonic)
    started_at: Optional[float] = None

    def result(self, *, text: Optional[str], success: bool, error: Optional[str]) -> ResearchResult:
        now = time.monotonic()
        return ResearchResult(
            job_id=self.job_id,
            session_id=self.session_id,
            persona=self.persona,
            bot=self.bot,
            question=self.question,
            text=text,
            success=success,
            error=error,
            reasons=list(self.reasons),
            options=dict(self.options or {}),
            notice=self.notice,
            status_label=self.status_label,
            created_at=self.created_at,
            started_at=self.started_at,
            completed_at=now,
            turn_index=self.turn_index,
            tool_call_id=self.tool_call_id,
        )


_JOBS: dict[str, _ResearchJob] = {}
_READY: dict[str, ResearchResult] = {}
_LOCK = asyncio.Lock()


def _extract_chat_text(resp: Any) -> str:
    """
    Extract content from a ChatCompletionResponse-like object.
    """
    try:
        choices = getattr(resp, "choices", None) or []
    except Exception:
        choices = []
    for choice in choices:
        message = getattr(choice, "message", None)
        if message is not None:
            content = getattr(message, "content", None)
            if content:
                return str(content)
        if hasattr(choice, "text"):
            try:
                text = getattr(choice, "text")
            except Exception:
                text = None
            if text:
                return str(text)
        if hasattr(choice, "model_dump"):
            try:
                dump = choice.model_dump()
            except Exception:
                dump = None
            if dump:
                msg = dump.get("message", {}) if isinstance(dump, dict) else {}
                content = msg.get("content")
                if content:
                    return str(content)
    if hasattr(resp, "content"):
        try:
            return str(getattr(resp, "content"))
        except Exception:
            pass
    return ""


async def _run_job(job: _ResearchJob) -> None:
    api_key = get_env("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is missing")
    if AsyncOpenAI is None:
        raise RuntimeError("openai package with AsyncOpenAI is required for research jobs")

    client = AsyncOpenAI(api_key=api_key)
    job.started_at = time.monotonic()

    fallback_model = (get_env("OPENAI_WEB_SEARCH_FALLBACK_MODEL") or "gpt-4.1").strip()
    models_to_try = [job.model]
    if fallback_model and fallback_model not in models_to_try:
        models_to_try.append(fallback_model)

    try:
        last_exc: Exception | None = None
        for model_name in models_to_try:
            use_responses = should_use_responses_api(model_name)
            reasoning_effort = job.reasoning_effort if supports_reasoning_effort(model_name) else None
            token_param = completion_token_parameter(model_name)

            if use_responses and not hasattr(client, "responses"):
                log.warning("Responses API not available; falling back to chat.completions for research")
                use_responses = False

            try:
                log.info(
                    "Research job %s using model=%s responses=%s opts=%s question=%s",
                    job.job_id,
                    model_name,
                    use_responses,
                    bool(job.options),
                    (job.question or "")[:120],
                )
                search_payload = build_web_search_tooling(
                    WebSearchDecision(should_search=bool(job.options), options=job.options)
                )
                if use_responses:
                    request_payload = {
                        "model": model_name,
                        "input": [
                            {"role": "system", "content": [{"type": "input_text", "text": job.system_message}]},
                            {"role": "user", "content": [{"type": "input_text", "text": job.user_prompt}]},
                        ],
                        "max_output_tokens": job.max_tokens,
                    }
                    if reasoning_effort:
                        request_payload["reasoning"] = {"effort": reasoning_effort}
                    if job.send_temperature is not None:
                        request_payload["temperature"] = job.send_temperature
                    # Responses API rejects `web_search_options`; pass only tooling.
                    request_payload.update(
                        build_web_search_tooling(
                            WebSearchDecision(should_search=bool(job.options), options=job.options),
                            include_options=False,
                        )
                    )
                    resp = await client.responses.create(**request_payload)
                    raw_text = _collect_output_text(resp)
                else:
                    request_payload = {
                        "model": model_name,
                        "messages": [
                            {"role": "system", "content": job.system_message},
                            {"role": "user", "content": job.user_prompt},
                        ],
                        "stream": False,
                    }
                    request_payload[token_param] = job.max_tokens
                    if job.send_temperature is not None:
                        request_payload["temperature"] = job.send_temperature
                    if search_payload:
                        log.debug(
                            "Skipping web search tooling for research model %s (chat.completions does not support it)",
                            model_name,
                        )
                    resp = await client.chat.completions.create(**request_payload)
                    raw_text = _extract_chat_text(resp)

                sanitized = guard_output(raw_text or "")
                result = job.result(text=sanitized, success=True, error=None)
                await _store_result(result, job)
                return
            except Exception as exc:
                last_exc = exc
                message = str(exc).lower()
                unsupported = any(
                    snippet in message
                    for snippet in (
                        "web search options not supported",
                        "web_search_options",
                        "web search is not enabled",
                        "type: web_search",
                    )
                )
                log.warning(
                    "Research job %s failed on model %s (responses=%s): %s",
                    job.job_id,
                    model_name,
                    use_responses,
                    exc,
                )
                if unsupported and model_name != fallback_model:
                    log.warning(
                        "Research model %s rejected web search tooling/options; retrying with fallback %s",
                        model_name,
                        fallback_model or "(none)",
                    )
                    continue
                if unsupported and model_name == fallback_model:
                    log.warning(
                        "Fallback research model %s still rejects web search tooling/options; retrying without web search.",
                        model_name,
                    )
                    try:
                        # Final graceful degradation: drop web_search to return a reply instead of empty.
                        if use_responses:
                            req = {
                                "model": model_name,
                                "input": [
                                    {"role": "system", "content": [{"type": "input_text", "text": job.system_message}]},
                                    {"role": "user", "content": [{"type": "input_text", "text": job.user_prompt}]},
                                ],
                                "max_output_tokens": job.max_tokens,
                            }
                            if reasoning_effort:
                                req["reasoning"] = {"effort": reasoning_effort}
                            if job.send_temperature is not None:
                                req["temperature"] = job.send_temperature
                            resp = await client.responses.create(**req)
                            raw_text = _collect_output_text(resp)
                        else:
                            req = {
                                "model": model_name,
                                "messages": [
                                    {"role": "system", "content": job.system_message},
                                    {"role": "user", "content": job.user_prompt},
                                ],
                                "stream": False,
                            }
                            req[token_param] = job.max_tokens
                            if job.send_temperature is not None:
                                req["temperature"] = job.send_temperature
                            resp = await client.chat.completions.create(**req)
                            raw_text = _extract_chat_text(resp)
                        sanitized = guard_output(raw_text or "")
                        result = job.result(text=sanitized, success=True, error=None)
                        await _store_result(result, job)
                        return
                    except Exception as inner_exc:
                        last_exc = inner_exc
                        # Fall through to raise
                raise
        if last_exc:
            raise last_exc
    except asyncio.CancelledError:
        raise
    except Exception as exc:  # pragma: no cover - defensive guard
        log.warning("Research job failed for session %s: %s", job.session_id, exc)
        failure = job.result(text=None, success=False, error=str(exc))
        await _store_result(failure, job)


async def _store_result(result: ResearchResult, job: _ResearchJob) -> None:
    async with _LOCK:
        _READY[result.session_id] = result
        _JOBS.pop(result.session_id, None)

    # Telemetry: release event with enriched fields
    try:
        from scripts import log_session

        log_session.log_web_research_released(
            job.bot,
            result.session_id,
            persona=job.persona,
            duration_ms=result.duration_ms,
            success=result.success,
            response_preview=(result.text or "")[:240],
            reasons=result.reasons,
            options=result.options,
            persona_notice=result.notice,
            status_label=result.status_label,
            research_turn=result.turn_index,
            tool_call_id=result.tool_call_id,
            result_age_ms=result.result_age_ms,
            source=job.source,
            io_mode=job.io_mode,
        )
    except Exception:
        pass

    # Log full research text into session log for admin visibility.
    if result.text and job.session_id:
        try:
            from scripts import log_session as _ls  # local import to avoid cycles
            payload = {
                "type": "web_research_result",
                "persona": job.persona,
                "text": result.text,
                "reasons": result.reasons,
                "options": result.options,
                "tool_call_id": result.tool_call_id,
            }
            _ls.log_event(
                job.bot,
                result.session_id,
                payload,
                persona=job.persona,
                io_mode=job.io_mode,
                source=job.source,
            )
            # Also write a synthetic bot_response so it appears in timelines.
            bot_payload = {
                "format": "text",
                "data": {
                    "type": "response_text",
                    "persona": job.persona,
                    "text": f"Web research result:\n{result.text}",
                },
            }
            _ls.log_bot_response(
                job.bot,
                result.session_id,
                bot_payload,
                persona=job.persona,
                io_mode=job.io_mode,
                source=job.source or "ws",
            )
        except Exception:
            pass

    if job.on_complete:
        try:
            maybe_coro = job.on_complete(result)
            if asyncio.iscoroutine(maybe_coro):
                await maybe_coro  # type: ignore[func-returns-value]
        except Exception:
            log.exception("Research completion callback failed (session=%s)", job.session_id)


async def enqueue_research(
    *,
    session_id: str,
    persona: str,
    bot: str,
    question: str,
    system_message: str,
    user_prompt: str,
    decision,
    model: Optional[str] = None,
    temperature: Optional[float] = None,
    max_tokens: Optional[int] = None,
    reasoning_effort: Optional[str] = None,
    turn_index: Optional[int] = None,
    source: Optional[str] = None,
    io_mode: Optional[str] = None,
    on_complete: Optional[Callable[[ResearchResult], Awaitable[None] | None]] = None,
) -> ResearchResult:
    """
    Schedule an asynchronous research job and return the queued result handle.
    """
    job_id = str(uuid.uuid4())
    model_name = (model or get_env("OPENAI_MODEL") or "gpt-4o").strip()
    send_temp, _ = resolve_chat_temperature(model_name, temperature if temperature is not None else 0.3)
    token_limit = max_tokens if max_tokens is not None else get_max_completion_tokens(model_name)

    job = _ResearchJob(
        job_id=job_id,
        session_id=session_id,
        persona=persona,
        bot=bot or "thevoice",
        question=question,
        system_message=system_message,
        user_prompt=user_prompt,
        model=model_name,
        send_temperature=send_temp,
        max_tokens=token_limit,
        reasoning_effort=reasoning_effort,
        reasons=list(getattr(decision, "reasons", []) or []),
        options=dict(getattr(decision, "options", {}) or {}),
        notice=getattr(decision, "notice", None),
        status_label=getattr(decision, "status_label", None),
        turn_index=turn_index,
        tool_call_id=job_id,
        source=source,
        io_mode=io_mode,
        on_complete=on_complete,
    )

    async with _LOCK:
        # Cancel any in-flight job for this session to avoid duplicated work
        existing = _JOBS.get(session_id)
        if existing and existing.task and not existing.task.done():
            existing.task.cancel()
        _JOBS[session_id] = job

    try:
        from scripts import log_session

        log_session.log_web_research_pending(
            job.bot,
            session_id,
            persona=persona,
            reasons=job.reasons,
            options=job.options,
            question_preview=(question or "")[:500],
            persona_notice=job.notice,
            status_label=job.status_label,
            research_turn=turn_index,
            tool_call_id=job.job_id,
            source=source,
            io_mode=io_mode,
        )
    except Exception:
        pass

    task = asyncio.create_task(_run_job(job))
    job.task = task

    # placeholder result for immediate bookkeeping
    return job.result(text=None, success=False, error=None)


async def consume_ready_result(session_id: str) -> Optional[ResearchResult]:
    """Return and clear the latest completed result for the session."""
    async with _LOCK:
        return _READY.pop(session_id, None)


async def cancel_for_session(session_id: str) -> None:
    """Cancel in-flight research for the session and drop ready results."""
    async with _LOCK:
        job = _JOBS.pop(session_id, None)
        _READY.pop(session_id, None)

    if job and job.task and not job.task.done():
        job.task.cancel()
        try:
            await job.task
        except asyncio.CancelledError:
            pass
        except Exception:
            log.debug("Research job cancellation raised for session %s", session_id)
