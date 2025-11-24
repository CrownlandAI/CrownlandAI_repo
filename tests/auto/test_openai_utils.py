import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from backend.core import openai_utils


def test_resolve_chat_temperature_gpt4o_honours_requested(monkeypatch):
    monkeypatch.delenv("OPENAI_USE_RESPONSES", raising=False)
    send, effective = openai_utils.resolve_chat_temperature("gpt-4o", 0.3)
    assert send == pytest.approx(0.3)
    assert effective == pytest.approx(0.3)


def test_resolve_chat_temperature_gpt5_locks_default(monkeypatch):
    monkeypatch.delenv("OPENAI_USE_RESPONSES", raising=False)
    send, effective = openai_utils.resolve_chat_temperature("gpt-5", 0.3)
    assert send is None  # locked to Responses default
    assert effective == pytest.approx(1.0)


def test_resolve_chat_temperature_default_not_forced_to_responses(monkeypatch):
    monkeypatch.delenv("OPENAI_USE_RESPONSES", raising=False)
    send, effective = openai_utils.resolve_chat_temperature("gpt-4o", None)
    assert send is None
    assert effective == pytest.approx(openai_utils.DEFAULT_CHAT_TEMPERATURE)


def test_should_use_responses_respects_overrides(monkeypatch):
    monkeypatch.delenv("OPENAI_USE_RESPONSES", raising=False)
    assert openai_utils.should_use_responses_api("gpt-5")
    assert openai_utils.should_use_responses_api("gpt-4o") is False

    monkeypatch.setenv("OPENAI_USE_RESPONSES", "0")
    assert openai_utils.should_use_responses_api("gpt-5") is False

    monkeypatch.setenv("OPENAI_USE_RESPONSES", "1")
    assert openai_utils.should_use_responses_api("gpt-4o") is True


def test_completion_token_parameter_switches_with_model():
    assert openai_utils.completion_token_parameter("gpt-5") == "max_completion_tokens"
    assert openai_utils.completion_token_parameter("gpt-4o") == "max_tokens"
