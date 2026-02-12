"""Lightweight rolling conversation memory shared by dialog endpoints."""
from __future__ import annotations

import re
from collections import deque
from dataclasses import dataclass
from typing import Deque, List, Optional


def _shorten(text: str, limit: int = 160) -> str:
    trimmed = (text or "").strip()
    if len(trimmed) <= limit:
        return trimmed
    return trimmed[: limit - 1].rstrip() + "…"


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _persona_label(name: str) -> str:
    label = (name or "assistant").strip()
    return label if label else "assistant"


def _first_sentence(text: str, limit: int = 160) -> str:
    match = re.search(r"(.+?[.!?])(\s|$)", text)
    snippet = match.group(1) if match else text
    return _shorten(snippet, limit)


@dataclass
class TurnSnippet:
    """Normalized representation of a single user/assistant exchange."""

    user: str
    bot: str


class SessionMemory:
    """Rolling conversation memory with lightweight summaries."""

    def __init__(self, *, max_turns: int = 5, max_summaries: int = 5) -> None:
        self._turns: Deque[TurnSnippet] = deque(maxlen=max_turns)
        self._summaries: Deque[str] = deque(maxlen=max_summaries)
        self._full_turns: List[TurnSnippet] = []

    def add_turn(self, user_text: str, bot_text: str) -> None:
        user_norm = _normalize_text(user_text)
        bot_norm = _normalize_text(bot_text)
        if not user_norm or not bot_norm:
            return
        snippet = TurnSnippet(user=user_norm, bot=bot_norm)
        self._turns.append(snippet)
        self._full_turns.append(snippet)
        summary_line = f"{_shorten(user_norm, 80)} → {_first_sentence(bot_norm, 160)}"
        self._summaries.append(summary_line)

    def summary_text(self) -> str:
        if not self._summaries:
            return ""
        return "\n".join(f"- {line}" for line in self._summaries)

    def format_recent_dialogue(self, persona: str, limit: int = 2) -> str:
        if not self._turns:
            return ""
        persona_name = _persona_label(persona)
        selected = list(self._turns)[-max(1, limit) :]
        lines: List[str] = []
        for turn in selected:
            lines.append(f"User: {turn.user}")
            lines.append(f"{persona_name}: {turn.bot}")
        return "\n".join(lines)

    def full_dialogue(self, persona: str) -> str:
        if not self._full_turns:
            return ""
        persona_name = _persona_label(persona)
        lines: List[str] = []
        for turn in self._full_turns:
            lines.append(f"User: {turn.user}")
            lines.append(f"{persona_name}: {turn.bot}")
        return "\n".join(lines)

    def build_augmented_prompt(self, prompt: str, persona: str, recent_limit: int = 2) -> str:
        sections: List[str] = []
        main = (prompt or "").strip()
        if main:
            sections.append(main)
        summary = self.summary_text()
        if summary:
            sections.append("Conversation summary:\n" + summary)
        recent = self.format_recent_dialogue(persona, recent_limit)
        if recent:
            sections.append("Recent dialogue:\n" + recent)
        return "\n\n".join(sections)

    def resolve_meta(self, kind: str, persona: str) -> Optional[str]:
        if not self._turns:
            return None
        latest = self._turns[-1]
        if kind == "topic_recap":
            summary = self._summaries[-1] if self._summaries else ""
            if summary:
                return f"We were discussing: {summary}"
            return f"You asked \"{latest.user}\" and I answered: {latest.bot}"
        if kind == "who_pronoun":
            return f"You asked \"{latest.user}\" and I responded: {latest.bot}"
        return None


def build_memory_sections(memory: SessionMemory, persona: str, *, recent_limit: int = 2) -> List[str]:
    """Return ready-to-use text sections summarizing the conversation."""

    sections: List[str] = []
    summary = memory.summary_text()
    if summary:
        sections.append("Conversation summary:\n" + summary)
    recent = memory.format_recent_dialogue(persona, limit=recent_limit)
    if recent:
        sections.append("Recent dialogue:\n" + recent)
    return sections


__all__ = ["SessionMemory", "build_memory_sections"]
