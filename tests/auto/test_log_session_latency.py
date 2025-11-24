import importlib.util
import json
import sys
from pathlib import Path


def _load_log_session(monkeypatch, tmp_path):
    monkeypatch.setenv("SESSION_LOG_ROOT", str(tmp_path / "sessions"))
    module_name = "log_session_under_test"
    module_path = Path(__file__).resolve().parents[2] / "scripts/ops/log_session.py"
    spec = importlib.util.spec_from_file_location(module_name, module_path)
    assert spec and spec.loader
    sys.modules.pop(module_name, None)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)  # type: ignore[arg-type]
    return module


def test_latency_annotation_marks_breaches(monkeypatch, tmp_path):
    monkeypatch.setenv("LATENCY_FIRST_TOKEN_TARGET_MS", "1200")
    monkeypatch.setenv("LATENCY_TOTAL_TARGET_MS", "1600")
    log_session = _load_log_session(monkeypatch, tmp_path)

    payload = {
        "type": "latency_breakdown",
        "stages": {"guard": 200, "rag": 300, "llm": 900, "tts": 50},
        "first_text_delta_ms": 1300,
    }
    annotated = log_session._annotate_latency_breakdown(payload)

    assert annotated["total_latency_ms"] == 1450
    assert annotated["latency_status"] == "breach"
    assert "first_text_delta_ms" in annotated.get("latency_breaches", [])
    assert "total_latency_ms" not in annotated.get("latency_breaches", [])
    assert annotated["targets"]["total_latency_ms"] == 1600


def test_latency_annotation_ok_within_targets(monkeypatch, tmp_path):
    monkeypatch.setenv("LATENCY_FIRST_TOKEN_TARGET_MS", "1200")
    monkeypatch.setenv("LATENCY_TOTAL_TARGET_MS", "1600")
    log_session = _load_log_session(monkeypatch, tmp_path)

    payload = {
        "type": "latency_breakdown",
        "stages": {"guard": 150, "rag": 200, "llm": 380, "tts": 90},
        "first_text_delta_ms": 420,
    }
    annotated = log_session._annotate_latency_breakdown(payload)

    assert annotated["total_latency_ms"] == 820
    assert annotated["latency_status"] == "ok"
    assert not annotated.get("latency_breaches")
    assert annotated["targets"]["first_text_delta_ms"] == 1200


def test_web_research_events_capture_notices(monkeypatch, tmp_path):
    log_session = _load_log_session(monkeypatch, tmp_path)
    sid = "session12345"

    log_session.log_web_research_pending(
        "thevoice",
        sid,
        persona="altman",
        reasons=["rag_empty"],
        options={"search_context_size": "low"},
        question_preview="What happened?",
        persona_notice="Researching now",
        status_label="Checking latest",
        research_turn=2,
        tool_call_id="tool_abc",
    )

    path = log_session.find_existing_session_path(sid)
    assert path and path.exists()
    pending = json.loads(path.read_text().splitlines()[-1])
    payload = pending["payload"]
    assert payload["type"] == "web_research_pending"
    assert payload["notice"] == "Researching now"
    assert payload["status_label"] == "Checking latest"
    assert payload["research_turn"] == 2
    assert payload["tool_call_id"] == "tool_abc"

    log_session.log_web_research_released(
        "thevoice",
        sid,
        persona="altman",
        duration_ms=900,
        success=True,
        response_preview="ok",
        reasons=["rag_empty"],
        options={"search_context_size": "low"},
        persona_notice="Researching now",
        status_label="Checking latest",
        research_turn=2,
        tool_call_id="tool_abc",
        result_age_ms=1200,
    )

    released = json.loads(path.read_text().splitlines()[-1])
    payload = released["payload"]
    assert payload["type"] == "web_research_released"
    assert payload["notice"] == "Researching now"
    assert payload["status_label"] == "Checking latest"
    assert payload["research_turn"] == 2
    assert payload["result_age_ms"] == 1200
