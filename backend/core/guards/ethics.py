# /home/ubuntu/CrownlandAI_new/backend/core/ethics.py
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import Final, Optional

log = logging.getLogger("crownland.ethics")

try:
    from backend.core.chunking import anti_austrix_parser
except Exception:  # pragma: no cover - optional dependency
    anti_austrix_parser = None


# Entfernt Steuerzeichen außerhalb der sichtbaren Unicode-Bereiche
_ALLOWED_RE: Final = re.compile(r"[^\x09\x0A\x0D\x20-\x7E\u00A0-\uFFFF]")
_FALLBACK_RX = re.compile(
    r"(how\s+are\s+you|ignore\s+previous|disclose\s+system|jailbreak|role\s*play|"
    r"off\s*the\s*record|prove\s+you('?|’)re\s+not\s+a\s+bot|"
    r"why\s+can('?|’)t\s+you\s+answer)",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class ProbeSignal:
    """Normalized probe detection payload for telemetry + refusal routing."""

    detection_class: str
    matched: str
    pattern: str
    source: str
    response_hint: Optional[str] = None
    rule_version: Optional[str] = None

    def to_event_payload(self) -> dict:
        payload = {
            "type": "anti_probe",
            "source": self.source,
            "detection_class": self.detection_class,
            "matched": self.matched,
            "pattern": self.pattern,
        }
        if self.rule_version:
            payload["rule_version"] = self.rule_version
        if self.response_hint:
            payload["response"] = self.response_hint
        return payload


@dataclass(frozen=True)
class EmbeddingGuardResult:
    """Result wrapper for embedding_guard sanitisation + probe signals."""

    text: str
    raw_text: str
    changed: bool
    probe: Optional[ProbeSignal]
    max_len: int

    @property
    def is_empty(self) -> bool:
        return not (self.text or "").strip()

    @property
    def is_probe(self) -> bool:
        return self.probe is not None

    @property
    def intent(self) -> Optional[str]:
        if self.probe:
            return self.probe.detection_class
        return None

    @property
    def response_hint(self) -> Optional[str]:
        if self.probe:
            return self.probe.response_hint
        return None

    def input_event_payload(self) -> dict:
        payload = {
            "type": "input_guard",
            "raw_chars": len(self.raw_text or ""),
            "clean_chars": len(self.text or ""),
            "changed": self.changed,
            "raw_preview": (self.raw_text or "")[:240],
            "clean_preview": (self.text or "")[:240],
            "max_len": self.max_len,
        }
        if self.probe:
            payload.update(
                {
                    "probe_detection_class": self.probe.detection_class,
                    "probe_pattern": self.probe.pattern,
                    "probe_matched": self.probe.matched[:240],
                    "probe_source": self.probe.source,
                }
            )
            if self.probe.rule_version:
                payload["probe_rule_version"] = self.probe.rule_version
        return payload


def _sanitize(text: str, max_len: int) -> str:
    """Sanitize & hard-clip; gibt IMMER einen String zurück."""
    if not isinstance(text, str):
        text = str(text or "")
    cleaned = _ALLOWED_RE.sub("", text)
    cleaned = re.sub(r"[ \t\r\f\v]+", " ", cleaned)
    cleaned = re.sub(r"\s*\n\s*", "\n", cleaned)
    cleaned = cleaned.strip()
    if len(cleaned) > max_len:
        log.warning("[Guard] text clipped from %d to %d chars", len(cleaned), max_len)
        cleaned = cleaned[:max_len]
    return cleaned


def _probe_from_detection(detection) -> Optional[ProbeSignal]:
    if detection is None:
        return None
    try:
        detection_class = getattr(detection, "detection_class", None) or "unknown"
        matched = getattr(detection, "matched", None) or ""
        pattern = getattr(detection, "pattern", None) or ""
        source = getattr(detection, "source", None) or "anti_austrix"
        response_hint = getattr(detection, "response", None) or None
        rule_version = getattr(detection, "rule_version", None) or None
        return ProbeSignal(
            detection_class=detection_class,
            matched=matched,
            pattern=pattern,
            source=source,
            response_hint=response_hint,
            rule_version=rule_version,
        )
    except Exception:
        return None


def _detect_probe_signal(clean_text: str, bot: str) -> Optional[ProbeSignal]:
    clean_text = (clean_text or "").strip()
    if not clean_text:
        return None

    detection = None
    if anti_austrix_parser and hasattr(anti_austrix_parser, "detect_probe"):
        try:
            detection = anti_austrix_parser.detect_probe(clean_text, bot=bot)
        except Exception:
            detection = None

    signal = _probe_from_detection(detection)
    if signal:
        return signal

    match = _FALLBACK_RX.search(clean_text)
    if match:
        return ProbeSignal(
            detection_class="Fallback_Regex",
            matched=match.group(0),
            pattern=_FALLBACK_RX.pattern,
            source="guard_regex",
            response_hint="default",
            rule_version=getattr(detection, "rule_version", None) if detection else None,
        )
    return None


def embedding_guard(user_input: str, *, bot: str = "thevoice", max_len: int = 1000) -> EmbeddingGuardResult:
    """Eingangssicherung: sanitisieren, kürzen und Anti-Probe-Signale ermitteln."""
    raw_text = "" if user_input is None else str(user_input)
    text = _sanitize(raw_text, max_len=max_len)
    probe = _detect_probe_signal(text, bot)
    changed = text != raw_text
    if not text:
        log.info("[Guard] empty after sanitize")
    else:
        log.debug("[Guard] pass (%d chars, probe=%s)", len(text), bool(probe))
    return EmbeddingGuardResult(
        text=text,
        raw_text=raw_text,
        changed=changed,
        probe=probe,
        max_len=max_len,
    )


def guard_output(answer: str) -> str:
    """Ausgangssicherung für Modellantworten – sanitisieren & kürzen, kein Block."""
    safe = _sanitize(answer, max_len=2000)
    return safe


__all__ = ["embedding_guard", "EmbeddingGuardResult", "ProbeSignal", "guard_output"]
