from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, Sequence

from backend.core.openai_utils import (
    get_web_search_context_size,
    get_web_search_location,
    is_web_search_enabled,
)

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


@dataclass
class WebSearchDecision:
    should_search: bool
    options: Dict[str, Any] = field(default_factory=dict)
    notice: str | None = None
    reasons: list[str] = field(default_factory=list)
    metadata: Dict[str, Any] = field(default_factory=dict)

    def add_reason(self, reason: str) -> None:
        if reason not in self.reasons:
            self.reasons.append(reason)


def _build_default_options() -> Dict[str, Any]:
    opts: Dict[str, Any] = {"search_context_size": get_web_search_context_size()}
    location = get_web_search_location()
    if location:
        opts["user_location"] = {"type": "approximate", "approximate": location}
    return opts


def _detect_current_events(question: str) -> bool:
    if not question:
        return False
    if _CURRENT_EVENTS_REGEX.search(question):
        return True
    if _TIME_RANGE_REGEX.search(question):
        return True
    return False


def _build_notice(persona: str) -> str:
    if persona and persona.strip():
        return (
            "Ich recherchiere gerade aktuelle Informationen und melde mich gleich mit einer Antwort."
        )
    return "Ich recherchiere gerade aktuelle Informationen und melde mich gleich mit einer Antwort."


def evaluate_web_search(
    question: str,
    persona: str,
    retrieved_chunks: Sequence[str] | None,
    *,
    rag_attempted: bool,
    bot: str = "thevoice",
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

    triggered = False
    if _detect_current_events(text):
        triggered = True
        decision.add_reason("current_events_language")

    if rag_attempted and (not retrieved_chunks or all(not (chunk or "").strip() for chunk in retrieved_chunks)):
        triggered = True
        decision.add_reason("rag_empty")

    if not triggered:
        decision.metadata["enabled"] = True
        decision.metadata["reason"] = "no_trigger"
        return decision

    decision.should_search = True
    decision.notice = _build_notice(persona)
    decision.options = _build_default_options()
    decision.metadata.update(
        {
            "enabled": True,
            "reason": "triggered",
        }
    )
    return decision
