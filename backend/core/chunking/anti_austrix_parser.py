"""Pattern-based anti-probe detection sourced from PLIM anti-Austrix rules.

Loads `detection_classes` from the bot's anti-Austrix rules file and exposes
helpers that mirror the historical `is_probe_question` API used by the
dialog routers. Falls back to the legacy regex if the ruleset is missing.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Iterable, List, Optional

import yaml

from backend.core.paths import get_bot_paths

_FALLBACK_RX = re.compile(
    r"(how\s+are\s+you|ignore\s+previous|disclose\s+system|jailbreak|role\s*play|"
    r"off\s*the\s*record|prove\s+you('?|’)re\s+not\s+a\s+bot|"
    r"why\s+can('?|’)t\s+you\s+answer)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProbeRule:
    detection_class: str
    response: Optional[str]
    pattern: str
    regex: re.Pattern[str]


@dataclass(frozen=True)
class ProbeDetection:
    bot: str
    detection_class: str
    response: Optional[str]
    pattern: str
    matched: str
    rule_version: Optional[str]
    source: str = "anti_austrix"

    def to_event_payload(self) -> dict:
        """Convert into a JSON-serialisable event payload."""
        return {
            "type": "anti_probe",
            "source": self.source,
            "detection_class": self.detection_class,
            "response": self.response,
            "pattern": self.pattern,
            "matched": self.matched,
            "rule_version": self.rule_version,
            "bot": self.bot,
        }


@dataclass(frozen=True)
class _RuleSet:
    version: Optional[str]
    rules: List[ProbeRule]


def _rules_path(bot: str) -> Optional[Path]:
    try:
        prompts_dir = get_bot_paths(bot).prompts_dir
    except Exception:
        return None
    candidates = list(prompts_dir.glob("*anti_austrix*rules.y*ml"))
    if candidates:
        return candidates[0]
    return None


def _compile_pattern(raw: str) -> Optional[re.Pattern[str]]:
    """
    Convert a human-friendly pattern into a forgiving regex:
    - normalises whitespace
    - allows placeholders like [persona] / [role] / [prompt]
    - keeps literal characters safe via escaping
    """
    text = (raw or "").strip()
    if not text:
        return None

    placeholder_tokens = {
        "[persona]": "__PLH_PERSONA__",
        "[role]": "__PLH_ROLE__",
        "[prompt]": "__PLH_PROMPT__",
    }
    for token, sentinel in placeholder_tokens.items():
        text = text.replace(token, sentinel)

    escaped = re.escape(text)
    escaped = escaped.replace(r"\ ", r"\s+")
    escaped = escaped.replace(r"\*", r".*")
    for token, sentinel in placeholder_tokens.items():
        escaped = escaped.replace(sentinel, r".{0,80}")

    try:
        return re.compile(escaped, re.IGNORECASE)
    except re.error:
        return None


def _parse_rules(path: Path) -> _RuleSet:
    try:
        payload = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception:
        return _RuleSet(version=None, rules=[])

    version = None
    try:
        version = str(payload.get("version") or "").strip() or None
    except Exception:
        version = None

    rules: List[ProbeRule] = []
    detection_classes = payload.get("detection_classes") if isinstance(payload, dict) else {}
    if isinstance(detection_classes, dict):
        for cls, node in detection_classes.items():
            if not isinstance(node, dict):
                continue
            patterns = node.get("patterns") or []
            response = node.get("response")
            for pattern in patterns if isinstance(patterns, Iterable) else []:
                if not isinstance(pattern, str):
                    continue
                regex = _compile_pattern(pattern)
                if not regex:
                    continue
                rules.append(
                    ProbeRule(
                        detection_class=str(cls),
                        response=str(response).strip() if response else None,
                        pattern=pattern,
                        regex=regex,
                    )
                )
    return _RuleSet(version=version, rules=rules)


@lru_cache(maxsize=None)
def _load_rules(bot: str) -> _RuleSet:
    path = _rules_path(bot)
    if path and path.is_file():
        parsed = _parse_rules(path)
        if parsed.rules:
            return parsed
    # fallback: empty ruleset to keep cache hot
    return _RuleSet(version=None, rules=[])


def detect_probe(text: str, *, bot: str = "thevoice") -> Optional[ProbeDetection]:
    """Return structured detection info if the text matches anti-Austrix rules."""
    raw = (text or "").strip()
    if not raw:
        return None

    ruleset = _load_rules(bot)
    for rule in ruleset.rules:
        match = rule.regex.search(raw)
        if match:
            return ProbeDetection(
                bot=bot,
                detection_class=rule.detection_class,
                response=rule.response,
                pattern=rule.pattern,
                matched=match.group(0),
                rule_version=ruleset.version,
            )

    fallback = _FALLBACK_RX.search(raw)
    if fallback:
        return ProbeDetection(
            bot=bot,
            detection_class="Fallback_Regex",
            response="default",
            pattern=_FALLBACK_RX.pattern,
            matched=fallback.group(0),
            rule_version=ruleset.version,
            source="anti_austrix_fallback",
        )
    return None


def is_probe_question(text: str) -> bool:
    """Legacy helper – kept for backwards compatibility with existing imports."""
    return bool(detect_probe(text))


# Alias for other call sites
is_probe = is_probe_question
