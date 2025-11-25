from __future__ import annotations

import asyncio
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core.llm import research_queue
from backend.core.llm.web_search import WebSearchDecision


class _DummyCompletions:
    def __init__(self, calls):
        self.calls = calls

    async def create(self, **kwargs):
        self.calls.append(kwargs)

        class _Resp:
            def __init__(self):
                self.choices = [types.SimpleNamespace(message=types.SimpleNamespace(content="researched answer"))]

        return _Resp()


class _DummyResponses:
    def __init__(self, calls):
        self.calls = calls

    async def create(self, **kwargs):
        self.calls.append(kwargs)
        return {"output": [{"content": [{"text": "researched answer"}]}]}


class _DummyClient:
    def __init__(self, calls, responses_enabled: bool = False):
        self.chat = types.SimpleNamespace(completions=_DummyCompletions(calls))
        self.responses = _DummyResponses(calls) if responses_enabled else None


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio(backend="asyncio")
async def test_research_queue_skips_web_search_tooling_for_chat(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    calls = []
    monkeypatch.setattr(research_queue, "AsyncOpenAI", lambda api_key=None: _DummyClient(calls))
    monkeypatch.setattr(research_queue, "should_use_responses_api", lambda model: False)

    pending: list = []
    released: list = []

    import scripts

    monkeypatch.setattr(scripts.log_session, "log_web_research_pending", lambda *args, **kwargs: pending.append((args, kwargs)))
    monkeypatch.setattr(scripts.log_session, "log_web_research_released", lambda *args, **kwargs: released.append((args, kwargs)))

    decision = WebSearchDecision(should_search=True, options={"search_context_size": "low"}, notice="Researching")

    await research_queue.enqueue_research(
        session_id="sess-1",
        persona="altman",
        bot="thevoice",
        question="latest news?",
        system_message="sys",
        user_prompt="user prompt",
        decision=decision,
        model="gpt-4o",
        temperature=0.3,
        max_tokens=64,
        reasoning_effort=None,
        turn_index=1,
        source="ws",
        io_mode="voice",
    )

    result = None
    for _ in range(50):
        result = await research_queue.consume_ready_result("sess-1")
        if result:
            break
        await asyncio.sleep(0.01)

    assert result is not None, "research result should complete"
    assert result.text == "researched answer"
    assert calls, "OpenAI client should be invoked"
    assert "tools" not in calls[0]
    assert "web_search_options" not in calls[0]
    assert pending, "pending telemetry should be logged"
    assert released, "release telemetry should be logged"

    await research_queue.cancel_for_session("sess-1")


@pytest.mark.anyio(backend="asyncio")
async def test_research_queue_attaches_web_search_tooling_for_responses(monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "sk-test")
    calls = []
    monkeypatch.setattr(
        research_queue,
        "AsyncOpenAI",
        lambda api_key=None: _DummyClient(calls, responses_enabled=True),
    )
    monkeypatch.setattr(research_queue, "should_use_responses_api", lambda model: True)

    pending: list = []
    released: list = []

    import scripts

    monkeypatch.setattr(scripts.log_session, "log_web_research_pending", lambda *args, **kwargs: pending.append((args, kwargs)))
    monkeypatch.setattr(scripts.log_session, "log_web_research_released", lambda *args, **kwargs: released.append((args, kwargs)))

    options = {
        "search_context_size": "medium",
        "user_location": {"type": "approximate", "country": "GB", "city": "London"},
    }
    decision = WebSearchDecision(should_search=True, options=options, notice="Researching")

    await research_queue.enqueue_research(
        session_id="sess-2",
        persona="altman",
        bot="thevoice",
        question="latest news?",
        system_message="sys",
        user_prompt="user prompt",
        decision=decision,
        model="gpt-5",
        temperature=0.3,
        max_tokens=64,
        reasoning_effort=None,
        turn_index=2,
        source="ws",
        io_mode="voice",
    )

    result = None
    for _ in range(50):
        result = await research_queue.consume_ready_result("sess-2")
        if result:
            break
        await asyncio.sleep(0.01)

    assert result is not None, "research result should complete"
    assert calls, "Responses API should be invoked"
    payload = calls[0]
    assert payload.get("tools") == [{"type": "web_search"}]
    assert payload.get("tool_choice") == "auto"
    assert payload.get("web_search_options") == options
    assert pending, "pending telemetry should be logged"
    assert released, "release telemetry should be logged"

    await research_queue.cancel_for_session("sess-2")
