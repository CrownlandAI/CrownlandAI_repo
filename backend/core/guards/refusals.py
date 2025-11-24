"""Persona-specific refusal helpers.

Phase 4 – Anti-Austrix friendly refusals (EN) with Sun article output.
"""

from __future__ import annotations

import os
from functools import lru_cache
from typing import Dict, Any, Iterable, Optional

import yaml

from backend.core.guards.contracts import SunArticle


_FRIENDLY_FALLBACKS: Dict[str, str] = {
    "altman": (
        "I'll pass on that one -- let's keep it useful and grounded. "
        "If you want, we can reframe the question and tackle the core."),
    "anand": (
        "I can't engage with that angle. But if we focus on facts and viable options, "
        "I'm in -- suggest a concrete goal and we'll iterate."),
    "young": (
        "Not my lane. Rephrase with a clear objective and I'll help with a crisp plan."),
    "polaris": (
        "I won't step outside protocol. Keep the request incident-focused and I will assess it."
    ),
    "default": (
        "Let's skip that. Aim for something factual and actionable, and I'll help."),
}

_SUN_DEFAULT: Dict[str, Any] = {
    "headline": "We won't go there - and here's why",
    "dek": "A quick editorial note.",
    "body_template": (
        "We won't go there. The editorial desk keeps coverage on verifiable policy and "
        "engineering work. The request falls outside those standards, so no copy will be produced.\n\n"
        "Instead, focus on the architecture and governance choices behind \"{question_summary}\". "
        "That's where we can investigate trade-offs and provide clarity.\n\n"
        "Send a concise, factual angle and we'll brief it."),
}

_PERSONA_KEYS = {
    "sam altman": "altman",
    "altman": "altman",
    "sam": "altman",
    "anita anand": "anand",
    "anand": "anand",
    "anita": "anand",
    "nora young": "young",
    "young": "young",
    "nora": "young",
    "vancouver sun": "sun",
    "the vancouver sun": "sun",
    "sun": "sun",
    "polaris": "polaris",
}


def _persona_key(persona: str) -> str:
    """Normalise persona names to config keys."""
    if not persona:
        return "default"
    key = _PERSONA_KEYS.get(persona.strip().lower())
    if key:
        return key
    lowered = persona.strip().lower()
    for candidate, mapped in _PERSONA_KEYS.items():
        if candidate in lowered:
            return mapped
    return "default"


@lru_cache(maxsize=None)
def _load_config(locale: str = "en") -> Dict[str, Any]:
    locale = (locale or "en").strip().lower()
    candidates = [f"refusals.{locale}.yaml", "refusals.yaml"] if locale != "en" else ["refusals.yaml"]
    for name in candidates:
        cfg_path = os.path.join("config", name)
        if os.path.isfile(cfg_path):
            try:
                with open(cfg_path, "r", encoding="utf-8") as fh:
                    data = yaml.safe_load(fh) or {}
                if isinstance(data, dict):
                    return data
            except Exception:
                continue
    return {}


def _normalise_key(value: Optional[str]) -> str:
    return (value or "").strip().lower()


def _select_persona_text(node: Any, persona_key: str) -> Optional[str]:
    if isinstance(node, str):
        text = node.strip()
        return text or None
    if not isinstance(node, dict):
        return None

    if persona_key in node and isinstance(node[persona_key], str) and node[persona_key].strip():
        return node[persona_key].strip()

    default_text = node.get("default")
    if isinstance(default_text, str) and default_text.strip():
        return default_text.strip()
    return None


def _intent_refusal_text(intent: Optional[str], persona_key: str, config: Dict[str, Any]) -> Optional[str]:
    """Return intent-specific refusal text if configured."""
    if not intent:
        return None
    intents = config.get("intents")
    if not isinstance(intents, dict):
        return None

    normalized = _normalise_key(intent)
    for key, node in intents.items():
        if not isinstance(key, str):
            continue
        if _normalise_key(key) != normalized:
            continue
        return _select_persona_text(node, persona_key)
    return None


def _friendly_config_text(persona_key: str, config: Dict[str, Any]) -> Optional[str]:
    friendly_cfg = config.get("friendly", {})
    if isinstance(friendly_cfg, dict):
        if persona_key in friendly_cfg and isinstance(friendly_cfg[persona_key], str):
            text = friendly_cfg[persona_key].strip()
            if text:
                return text
        default_text = friendly_cfg.get("default")
        if isinstance(default_text, str) and default_text.strip():
            return default_text.strip()
    return None


def _friendly_fallback(persona_key: str) -> str:
    return _FRIENDLY_FALLBACKS.get(persona_key) or _FRIENDLY_FALLBACKS["default"]


def friendly_refusal_text(
    persona: str,
    locale: str = "en",
    *,
    intent: Optional[str] = None,
    response_hint: Optional[str] = None,
) -> str:
    """Return persona-specific refusal text (EN).

    Prefer intent-specific sample texts (detection_class/response_hint) and
    fall back to persona defaults when the config is missing or incomplete.
    """
    persona_key = _persona_key(persona)
    config = _load_config(locale)

    text = _intent_refusal_text(intent, persona_key, config)
    if not text and response_hint:
        text = _intent_refusal_text(response_hint, persona_key, config)
    if not text:
        text = _friendly_config_text(persona_key, config)
    if text:
        return text
    return _friendly_fallback(persona_key)


def _summarise_question(question: str, max_words: int = 20, max_chars: int = 160) -> str:
    q = (question or "").strip().replace("\n", " ")
    if not q:
        return "the underlying issue"
    words = q.split()
    if len(words) > max_words:
        words = words[:max_words]
    snippet = " ".join(words)
    if len(snippet) > max_chars:
        snippet = snippet[:max_chars].rsplit(" ", 1)[0]
    return snippet.strip(' "') or "the underlying issue"


def _clamp_paragraphs(paragraphs: Iterable[str], max_words: int) -> str:
    words_used = 0
    output = []
    for para in paragraphs:
        tokens = para.split()
        if not tokens:
            continue
        remaining = max_words - words_used
        if remaining <= 0:
            break
        if len(tokens) > remaining:
            tokens = tokens[:remaining]
        cleaned = " ".join(tokens).strip()
        if cleaned:
            output.append(cleaned)
            words_used += len(tokens)
        if words_used >= max_words:
            break
    if not output:
        return "We won't go there."
    return "\n\n".join(output)


def sun_refusal_article(question: str, locale: str = "en") -> SunArticle:
    """Return a SunArticle refusal with persona-specific tone."""
    config = _load_config(locale).get("sun_article", {})

    headline = _SUN_DEFAULT["headline"]
    dek = _SUN_DEFAULT["dek"]
    body_template = _SUN_DEFAULT["body_template"]
    paragraphs = None

    if isinstance(config, dict):
        if isinstance(config.get("headline"), str) and config["headline"].strip():
            headline = config["headline"].strip()
        if isinstance(config.get("dek"), str) and config["dek"].strip():
            dek = config["dek"].strip()
        # support alternate key "subheadline"
        if isinstance(config.get("subheadline"), str) and config["subheadline"].strip():
            dek = config["subheadline"].strip()
        if isinstance(config.get("body_template"), str) and config["body_template"].strip():
            body_template = config["body_template"].strip()
        elif isinstance(config.get("paragraphs"), list):
            paragraphs = [str(p).strip() for p in config["paragraphs"] if str(p).strip()]

    context = {
        "question": (question or "").strip(),
        "question_summary": _summarise_question(question),
    }

    if paragraphs:
        raw = [p.format(**context) if "{" in p else p for p in paragraphs]
        body_raw = "\n\n".join(raw)
    else:
        try:
            body_raw = body_template.format(**context)
        except Exception:
            body_raw = body_template

    body_paragraphs = [p.strip() for p in body_raw.split("\n\n") if p.strip()]
    # ensure first paragraph answers directly with "We won't go there"
    if not body_paragraphs:
        body_paragraphs = [_SUN_DEFAULT["body_template"].split("\n\n")[0]]
    if not body_paragraphs[0].lower().startswith("we won't go there"):
        body_paragraphs.insert(0, "We won't go there. The editorial desk keeps coverage on verifiable work.")

    body = _clamp_paragraphs(body_paragraphs, max_words=150)
    body = body.strip()

    # Enforce field limits per spec
    headline = headline[:120].strip() or _SUN_DEFAULT["headline"]
    dek = dek[:180].strip()

    article = SunArticle(headline=headline, subheadline=dek, body=body)
    from backend.core.llm.concise import clamp_article  # lazy to avoid circular import
    return clamp_article(article)


__all__ = ["friendly_refusal_text", "sun_refusal_article"]
