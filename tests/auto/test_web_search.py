from datetime import date, timedelta

from backend.core.llm.web_search import evaluate_web_search


def test_web_search_disabled(monkeypatch):
    monkeypatch.delenv("ENABLE_OPENAI_WEB_SEARCH", raising=False)
    decision = evaluate_web_search(
        "What is happening today in Vancouver?",
        "polaris",
        [],
        rag_attempted=True,
        bot="polaris",
    )
    assert decision.should_search is False
    assert decision.reasons == []


def test_web_search_blocked_without_capability(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    decision = evaluate_web_search(
        "Latest breaking news about the AI safety summit today?",
        "Altman",
        [],
        rag_attempted=True,
        bot="thevoice",
    )
    assert decision.should_search is False
    assert "capability_missing" in decision.reasons
    assert decision.metadata.get("reason") == "capability_missing"


def test_web_search_triggers_on_current_events(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    monkeypatch.delenv("OPENAI_WEB_SEARCH_LOCATION", raising=False)
    decision = evaluate_web_search(
        "Latest breaking news about the AI safety summit today?",
        "polaris",
        [],
        rag_attempted=False,
        bot="polaris",
    )
    assert decision.should_search is True
    assert "current_events_language" in decision.reasons
    assert decision.options.get("search_context_size") == "low"


def test_web_search_triggers_on_rag_empty(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "true")
    monkeypatch.delenv("OPENAI_WEB_SEARCH_LOCATION", raising=False)
    decision = evaluate_web_search(
        "Give me the government briefing for this year",
        "polaris",
        [],
        rag_attempted=True,
        bot="polaris",
    )
    assert decision.should_search is True
    assert "rag_empty" in decision.reasons


def test_web_search_includes_location_when_configured(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "on")
    monkeypatch.setenv("OPENAI_WEB_SEARCH_LOCATION", "country=CA,region=BC,city=Vancouver")
    decision = evaluate_web_search(
        "Any recent wildfire alerts this week?",
        "polaris",
        [],
        rag_attempted=True,
        bot="polaris",
    )
    assert decision.should_search
    location = decision.options.get("user_location", {})
    assert location.get("type") == "approximate"
    assert location.get("country") == "CA"
    assert location.get("region") == "BC"
    assert location.get("city") == "Vancouver"
    assert "approximate" not in location


def test_web_search_triggers_on_stale_vectorstore(monkeypatch):
    from backend.core import llm

    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    stale_days = 90

    def _fake_meta(bot: str):
        return llm.web_search._VectorMetaSummary(
            latest_date=date.today() - timedelta(days=stale_days),
            days_since_latest=stale_days,
        )

    monkeypatch.setattr(llm.web_search, "_vector_meta_summary", _fake_meta)
    decision = evaluate_web_search(
        "Any breaking news today about climate change?",
        "polaris",
        ["stub chunk"],
        rag_attempted=True,
        bot="polaris",
    )
    assert decision.should_search is True
    assert "stale_vectorstore" in decision.reasons


def test_web_search_triggers_on_explicit_request(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    decision = evaluate_web_search(
        "Please Google the current situation and give me an update.",
        "polaris",
        [],
        rag_attempted=False,
        bot="polaris",
    )
    assert decision.should_search is True
    assert "user_requested_search" in decision.reasons


def test_model_vote_can_trigger(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    monkeypatch.setenv("OPENAI_WEB_SEARCH_MODEL_VOTE", "1")
    from backend.core import llm

    monkeypatch.setattr(
        llm.web_search,
        "_run_model_vote",
        lambda *_, **__: llm.web_search._ModelVoteResult(
            should_search=True,
            decision="yes",
            reason="needs fresh data",
            raw='{"should_search": true, "reason": "fresh data"}',
            model="gpt-4o-mini",
        ),
    )
    decision = evaluate_web_search(
        "Explain the benefits of recycling.",
        "polaris",
        [],
        rag_attempted=False,
        bot="polaris",
    )
    assert decision.should_search is True
    assert "model_vote" in decision.reasons
    assert decision.metadata.get("model_vote", {}).get("decision") == "yes"


def test_model_vote_decline(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    monkeypatch.setenv("OPENAI_WEB_SEARCH_MODEL_VOTE", "1")
    from backend.core import llm

    monkeypatch.setattr(
        llm.web_search,
        "_run_model_vote",
        lambda *_, **__: llm.web_search._ModelVoteResult(
            should_search=False,
            decision="no",
            reason="not current",
            raw='{"should_search": false, "reason": "static"}',
            model="gpt-4o-mini",
        ),
    )
    decision = evaluate_web_search(
        "Tell me about photosynthesis basics.",
        "polaris",
        [],
        rag_attempted=False,
        bot="polaris",
    )
    assert decision.should_search is False
    meta = decision.metadata.get("model_vote", {})
    assert meta.get("decision") == "no"
    assert not decision.reasons


def test_model_vote_timeout(monkeypatch):
    monkeypatch.setenv("ENABLE_OPENAI_WEB_SEARCH", "1")
    monkeypatch.setenv("OPENAI_WEB_SEARCH_MODEL_VOTE", "1")
    from backend.core import llm

    monkeypatch.setattr(
        llm.web_search,
        "_run_model_vote",
        lambda *_, **__: llm.web_search._ModelVoteResult(
            should_search=False,
            decision="timeout",
            reason="timeout",
            raw="",
            model="gpt-4o-mini",
            timed_out=True,
            error="timed out",
        ),
    )
    decision = evaluate_web_search(
        "Give me an overview of penguin habitats.",
        "polaris",
        [],
        rag_attempted=False,
        bot="polaris",
    )
    assert decision.should_search is False
    meta = decision.metadata.get("model_vote", {})
    assert meta.get("decision") == "timeout"
    assert meta.get("timed_out") is True
