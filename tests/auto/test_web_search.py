import os

from backend.core.llm.web_search import evaluate_web_search


def test_web_search_disabled(monkeypatch):
    monkeypatch.delenv("ENABLE_OPENAI_WEB_SEARCH", raising=False)
    decision = evaluate_web_search(
        "What is happening today in Vancouver?",
        "Altman",
        [],
        rag_attempted=True,
    )
    assert decision.should_search is False
    assert decision.reasons == []


def test_web_search_triggers_on_current_events(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    monkeypatch.delenv("OPENAI_WEB_SEARCH_LOCATION", raising=False)
    decision = evaluate_web_search(
        "Latest breaking news about the AI safety summit today?",
        "Altman",
        [],
        rag_attempted=False,
    )
    assert decision.should_search is True
    assert "current_events_language" in decision.reasons
    assert decision.options.get("search_context_size") == "low"


def test_web_search_triggers_on_rag_empty(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "true")
    monkeypatch.delenv("OPENAI_WEB_SEARCH_LOCATION", raising=False)
    decision = evaluate_web_search(
        "Give me the government briefing for this year",
        "Altman",
        [],
        rag_attempted=True,
    )
    assert decision.should_search is True
    assert "rag_empty" in decision.reasons


def test_web_search_includes_location_when_configured(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "on")
    monkeypatch.setenv("OPENAI_WEB_SEARCH_LOCATION", "country=CA,region=BC,city=Vancouver")
    decision = evaluate_web_search(
        "Any recent wildfire alerts this week?",
        "Altman",
        [],
        rag_attempted=True,
    )
    assert decision.should_search
    location = decision.options.get("user_location", {})
    assert location.get("type") == "approximate"
    approx = location.get("approximate", {})
    assert approx.get("country") == "CA"
    assert approx.get("region") == "BC"
    assert approx.get("city") == "Vancouver"
