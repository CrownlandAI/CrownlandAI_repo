from __future__ import annotations

import re
import json
from dataclasses import dataclass, field
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path
from typing import Any, Dict, Optional, Sequence

import yaml

from backend.core.openai_utils import (
    get_web_search_context_size,
    get_web_search_location,
    is_web_search_enabled,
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

    if not triggered:
        decision.metadata["enabled"] = True
        decision.metadata["reason"] = "no_trigger"
        return decision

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
