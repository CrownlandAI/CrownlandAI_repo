from __future__ import annotations

import re
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import yaml

from backend.core.env import get_env
from backend.core.openai_utils import (
    get_web_search_context_size,
    get_web_search_location,
    get_web_search_model_vote_model,
    get_web_search_model_vote_timeout_ms,
    is_web_search_enabled,
    is_web_search_model_vote_enabled,
)
from backend.core.paths import get_bot_paths, get_embeddings_dir

_CURRENT_EVENTS_REGEX = re.compile(
    r"\b("
    r"aktuell(?:e|en)?|"
    r"breaking|recent|latest|headline|news|"
    r"heute|jetzt|gerade|soeben|"
    r"today|tonight|this\s+(?:morning|afternoon|evening|week|month|year)|"
    r"in\s+den\s+letzten|in\s+the\s+last|just\s+(?:now|happened)|update|updates|"
    r"neuest(?:e|en)|vor\s+kurzem"
    r")\b",
    re.IGNORECASE,
)

_TIME_RANGE_REGEX = re.compile(
    r"\b("
    r"202[4-9]|"
    r"letzte[nmr]?|"
    r"past\s+(?:24\s*h|day|days|week|month|months)"
    r")\b",
    re.IGNORECASE,
)

_EXPLICIT_SEARCH_REGEX = re.compile(
    r"\b("
    r"google|googeln|googling|"
    r"web\s*search|websuche|"
    r"search\s+the\s+web|search\s+online|"
    r"look\s+.*up\s+online|"
    r"recherchier(?:e|en)|recherche|recherchiere|"
    r"check\s+online|check\s+the\s+internet"
    r")\b",
    re.IGNORECASE,
)


@dataclass
class WebSearchDecision:
    should_search: bool
    options: Dict[str, Any] = field(default_factory=dict)
    notice: str | None = None
    status_label: str | None = None
    reasons: list[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def add_reason(self, reason: str) -> None:
        if reason not in self.reasons:
            self.reasons.append(reason)


@dataclass
class _ModelVoteResult:
    should_search: bool
    decision: str
    reason: str | None = None
    model: str | None = None
    timed_out: bool = False
    error: str | None = None
    raw: str | None = None


def _build_default_options() -> Dict[str, Any]:
    opts: Dict[str, Any] = {"search_context_size": get_web_search_context_size()}
    location = get_web_search_location()
    if location:
        loc = dict(location)
        loc.setdefault("type", "approximate")
        opts["user_location"] = loc
    return opts


def build_web_search_tooling(decision: WebSearchDecision | None, *, include_options: bool = True) -> Dict[str, Any]:
    """
    Construct the payload fragments required to enable OpenAI web search.
    Returns an empty dict when search is disabled or options are missing.
    """
    if not decision or not decision.should_search:
        return {}
    options = dict(decision.options or {}) if include_options else {}
    return {
        "tools": [{"type": "web_search"}],
        "tool_choice": "auto",
        **({"web_search_options": options} if options else {}),
    }


def _detect_current_events(question: str) -> bool:
    if not question:
        return False
    if _CURRENT_EVENTS_REGEX.search(question):
        return True
    if _TIME_RANGE_REGEX.search(question):
        return True
    return False


def _detect_explicit_search_request(question: str) -> bool:
    if not question:
        return False
    return bool(_EXPLICIT_SEARCH_REGEX.search(question))


def _build_notice(
    persona: str,
    *,
    override: str | None = None,
    bot_notice: str | None = None,
    label_override: str | None = None,
    bot_label: str | None = None,
) -> tuple[str, str]:
    """Return persona- and bot-aware notice + status label."""
    default_notice = "I'm looking up current information and will return with an update."
    notice = (override or bot_notice or default_notice).strip()
    label = (label_override or bot_label or notice or default_notice).strip()
    return notice, label


@dataclass(frozen=True)
class _VectorMetaSummary:
    latest_date: Optional[date]
    days_since_latest: Optional[int]


def _parse_date(value: str | None) -> Optional[date]:
    if not value:
        return None
    raw = value.strip()
    if not raw:
        return None
    for fmt in ("%Y-%m-%d", "%Y/%m/%d"):
        try:
            return datetime.strptime(raw, fmt).date()
        except ValueError:
            continue
    return None


@lru_cache(maxsize=None)
def _vector_meta_summary(bot: str) -> _VectorMetaSummary:
    """Return freshness information for the bot's vector store."""
    try:
        base = get_embeddings_dir(bot)
    except Exception:
        base = None
    meta_path = (base / "all" / "meta.json") if base else None
    dates: list[date] = []
    if meta_path and meta_path.is_file():
        try:
            payload = json.loads(meta_path.read_text(encoding="utf-8"))
            for entry in payload.get("metadata", []):
                d = _parse_date(str(entry.get("date_valid", "")).strip())
                if d:
                    dates.append(d)
        except Exception:
            pass
    if not dates:
        return _VectorMetaSummary(latest_date=None, days_since_latest=None)
    latest = max(dates)
    try:
        delta = (date.today() - latest).days
    except Exception:
        delta = None
    return _VectorMetaSummary(latest_date=latest, days_since_latest=delta)


@dataclass(frozen=True)
class _PolicyFlags:
    bot_opt_in: Optional[bool]
    persona_opt_in: Optional[bool]
    capability_enabled: bool
    persona_notice: Optional[str]
    persona_label: Optional[str]
    bot_notice: Optional[str]
    bot_label: Optional[str]

    @property
    def allowed(self) -> bool:
        """Web search is allowed only with explicit opt-in + capability."""
        persona_ok = bool(self.persona_opt_in)
        bot_ok = bool(self.bot_opt_in)
        opt_in = persona_ok or bot_ok
        return opt_in and self.capability_enabled


def _normalise_persona(persona: str) -> str:
    return (persona or "").strip().lower()


def _extract_vote_text(resp: Any) -> str:
    """
    Extract content from a ChatCompletion-like response for the model vote.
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


def _parse_model_vote(raw_text: str) -> tuple[bool, str | None]:
    """
    Parse the model vote output into a bool + optional reason.
    """
    text = (raw_text or "").strip()
    if not text:
        return False, None
    try:
        data = json.loads(text)
        if isinstance(data, str):
            data = json.loads(data)
    except Exception:
        data = None

    if isinstance(data, dict):
        should = data.get("should_search")
        reason = data.get("reason")
        reason_text = str(reason).strip() if reason is not None else None
        if isinstance(should, str):
            should_flag = should.strip().lower() in {"yes", "true", "1", "search", "y"}
        else:
            should_flag = bool(should)
        return should_flag, reason_text

    lowered = text.lower()
    if lowered.startswith("yes") or "should_search" in lowered and "true" in lowered:
        return True, text
    if lowered.startswith("no"):
        return False, text
    return False, text


def _run_model_vote(
    question: str,
    persona: str,
    bot: str,
    *,
    rag_attempted: bool,
    rag_empty_streak: int,
    vector_meta: _VectorMetaSummary,
) -> _ModelVoteResult:
    """
    Optional lightweight model call that votes on whether to trigger web search.
    """
    if not is_web_search_model_vote_enabled():
        return _ModelVoteResult(
            should_search=False,
            decision="disabled",
            reason="feature_disabled",
            model=None,
        )

    api_key = get_env("OPENAI_API_KEY")
    if not api_key:
        return _ModelVoteResult(
            should_search=False,
            decision="error",
            reason="missing_api_key",
            error="OPENAI_API_KEY is missing",
            model=None,
        )

    try:  # import lazily to keep optional dependency soft
        from openai import OpenAI  # type: ignore
    except Exception as exc:  # pragma: no cover - defensive
        return _ModelVoteResult(
            should_search=False,
            decision="error",
            reason="openai_import_failed",
            error=str(exc),
            model=None,
        )

    model_name = get_web_search_model_vote_model()
    timeout_ms = get_web_search_model_vote_timeout_ms()
    timeout_s = max(timeout_ms, 250) / 1000
    system_prompt = (
        "You are a strict router that decides whether a live web search is required. "
        "Respond ONLY with JSON: {\"should_search\": true|false, \"reason\": \"<why>\"}. "
        "Say false unless the question clearly needs up-to-date or missing information."
    )
    latest_date = vector_meta.latest_date.isoformat() if vector_meta.latest_date else "unknown"
    payload = (
        f"bot={bot} persona={persona} "
        f"rag_attempted={bool(rag_attempted)} rag_empty_streak={rag_empty_streak} "
        f"vector_latest={latest_date} vector_days_since_latest={vector_meta.days_since_latest}\n"
        f"Question: {question}"
    )

    try:
        client = OpenAI(api_key=api_key, timeout=timeout_s)
        resp = client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": payload},
            ],
            max_tokens=64,
            temperature=0,
            timeout=timeout_s,
        )
    except Exception as exc:
        message = str(exc)
        timed_out = "timeout" in message.lower() or "timed out" in message.lower()
        return _ModelVoteResult(
            should_search=False,
            decision="timeout" if timed_out else "error",
            reason="timeout" if timed_out else "request_failed",
            error=message,
            timed_out=timed_out,
            model=model_name,
        )

    raw_text = _extract_vote_text(resp)
    should_search, parsed_reason = _parse_model_vote(raw_text)
    return _ModelVoteResult(
        should_search=should_search,
        decision="yes" if should_search else "no",
        reason=parsed_reason,
        raw=raw_text,
        model=model_name,
    )


@lru_cache(maxsize=None)
def _load_persona_flags(bot: str, persona: str) -> _PolicyFlags:
    """Resolve capability flags from persona- and bot-level configs."""
    bot_paths = get_bot_paths(bot)
    persona_key = _normalise_persona(persona)
    persona_opt_in: Optional[bool] = None
    persona_notice: Optional[str] = None
    persona_label: Optional[str] = None
    try:
        prof_path: Path = bot_paths.persona_profile
        if prof_path.is_file() and prof_path.suffix.lower() in {".yaml", ".yml"}:
            data = yaml.safe_load(prof_path.read_text(encoding="utf-8")) or {}
            persona_map = data.get("personas", {}) or {}
            persona_node = persona_map.get(persona_key) or persona_map.get(persona_key.replace(" ", "_")) or {}
            if isinstance(persona_node, dict):
                if "allow_web_search" in persona_node:
                    persona_opt_in = bool(persona_node.get("allow_web_search"))
                persona_notice = (persona_node.get("research_notice") or persona_node.get("web_research_notice")) or None
                persona_label = (
                    persona_node.get("research_status_label")
                    or persona_node.get("web_research_status_label")
                    or persona_node.get("research_label")
                    or None
                )
    except Exception:
        pass

    bot_opt_in: Optional[bool] = None
    bot_notice: Optional[str] = None
    bot_label: Optional[str] = None
    capabilities: set[str] = set()
    try:
        profile_candidates = list(bot_paths.prompts_dir.glob("*botprofile*.y*ml"))
        for candidate in profile_candidates:
            try:
                payload = yaml.safe_load(candidate.read_text(encoding="utf-8")) or {}
            except Exception:
                continue
            if isinstance(payload, dict):
                if bot_opt_in is None and "allow_web_search" in payload:
                    bot_opt_in = bool(payload.get("allow_web_search"))
                caps = payload.get("capabilities") or []
                if isinstance(caps, (list, tuple, set)):
                    capabilities.update({str(c).strip().lower() for c in caps if str(c).strip()})
                if not bot_notice:
                    bot_notice = (payload.get("research_notice") or payload.get("web_research_notice")) or None
                if not bot_label:
                    bot_label = (
                        payload.get("research_status_label")
                        or payload.get("web_research_status_label")
                        or payload.get("research_label")
                        or None
                    )
            # prefer the first valid botprofile and stop
            if bot_opt_in is not None or capabilities:
                break
    except Exception:
        pass

    capability_enabled = "realtime_web_search" in capabilities if capabilities else False
    return _PolicyFlags(
        bot_opt_in=bot_opt_in,
        persona_opt_in=persona_opt_in,
        capability_enabled=capability_enabled,
        persona_notice=persona_notice,
        persona_label=persona_label,
        bot_notice=bot_notice,
        bot_label=bot_label,
    )


def evaluate_web_search(
    question: str,
    persona: str,
    retrieved_chunks: Sequence[str] | None,
    *,
    rag_attempted: bool,
    bot: str = "thevoice",
    rag_empty_streak: int = 0,
) -> WebSearchDecision:
    """
    Decide whether OpenAI web search should be activated for the given prompt.
    """
    decision = WebSearchDecision(should_search=False, metadata={"bot": bot})
    if not is_web_search_enabled():
        decision.metadata["enabled"] = False
        return decision

    text = (question or "").strip()
    if not text:
        decision.metadata["enabled"] = True
        decision.metadata["reason"] = "empty_question"
        return decision

    flags = _load_persona_flags(bot, persona)
    decision.metadata.update(
        {
            "policy_bot_opt_in": flags.bot_opt_in,
            "policy_persona_opt_in": flags.persona_opt_in,
            "policy_capability": flags.capability_enabled,
        }
    )

    if not flags.capability_enabled:
        decision.metadata["enabled"] = True
        decision.metadata["reason"] = "capability_missing"
        decision.add_reason("capability_missing")
        return decision
    if not flags.allowed:
        decision.metadata["enabled"] = True
        decision.metadata["reason"] = "opt_in_missing"
        decision.add_reason("opt_in_missing")
        return decision

    triggered = False
    if _detect_explicit_search_request(text):
        triggered = True
        decision.add_reason("user_requested_search")

    if _detect_current_events(text):
        triggered = True
        decision.add_reason("current_events_language")

    if rag_attempted and (not retrieved_chunks or all(not (chunk or "").strip() for chunk in retrieved_chunks)):
        triggered = True
        decision.add_reason("rag_empty")
        if rag_empty_streak >= 2:
            decision.add_reason("rag_empty_streak")

    meta = _vector_meta_summary(bot)
    if _detect_current_events(text) and meta.days_since_latest is not None and meta.days_since_latest > 30:
        triggered = True
        decision.add_reason("stale_vectorstore")
    if meta.latest_date:
        decision.metadata["vectorstore_latest"] = meta.latest_date.isoformat()
    if meta.days_since_latest is not None:
        decision.metadata["vectorstore_days_since_latest"] = meta.days_since_latest

    if triggered:
        decision.should_search = True
        notice, label = _build_notice(
            persona,
            override=flags.persona_notice,
            bot_notice=flags.bot_notice,
            label_override=flags.persona_label,
            bot_label=flags.bot_label,
        )
        decision.notice = notice
        decision.status_label = label
        decision.options = _build_default_options()
        decision.metadata.update(
            {
                "enabled": True,
                "reason": "triggered",
            }
        )
        return decision

    vote_result = _run_model_vote(
        text,
        persona,
        bot,
        rag_attempted=rag_attempted,
        rag_empty_streak=rag_empty_streak,
        vector_meta=meta,
    )
    decision.metadata["model_vote"] = {
        "enabled": is_web_search_model_vote_enabled(),
        "decision": vote_result.decision,
        "reason": vote_result.reason,
        "model": vote_result.model,
        "timed_out": vote_result.timed_out,
        "error": vote_result.error,
    }
    if vote_result.raw:
        preview = vote_result.raw[:400]
        decision.metadata["model_vote"]["raw"] = preview

    if vote_result.should_search:
        decision.add_reason("model_vote")
        decision.should_search = True
        notice, label = _build_notice(
            persona,
            override=flags.persona_notice,
            bot_notice=flags.bot_notice,
            label_override=flags.persona_label,
            bot_label=flags.bot_label,
        )
        decision.notice = notice
        decision.status_label = label
        decision.options = _build_default_options()
        decision.metadata.update(
            {
                "enabled": True,
                "reason": "triggered",
            }
        )
        return decision

    decision.metadata["enabled"] = True
    decision.metadata["reason"] = "no_trigger"
    return decision
