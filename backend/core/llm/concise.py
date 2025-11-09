"""Conciseness utilities for post-processing persona outputs."""

from __future__ import annotations

import html
import re
from typing import Iterable, Mapping, MutableMapping, Optional, Sequence

from backend.core.guards.contracts import SunArticle

_SENTENCE_BOUNDARY = re.compile(r"(?<=[.!?])\s+")
_TAG_RE = re.compile(r"<[^>]+>")
_PARAGRAPH_RE = re.compile(r"<p[^>]*>(.*?)</p>", re.IGNORECASE | re.DOTALL)

_DEFAULT_LIMITS = {
    "headline_max_chars": 120,
    "dek_max_chars": 180,
    "body_max_words": 150,
    "body_max_sentences": 6,
    "first_paragraph_max_sentences": 3,
    "first_paragraph_max_words": 70,
}


def _clean_string(text: str) -> str:
    if not isinstance(text, str):
        text = str(text or "")
    return text.strip()


def _split_sentences(text: str) -> Sequence[str]:
    stripped = _clean_string(text)
    if not stripped:
        return ()
    parts = _SENTENCE_BOUNDARY.split(stripped)
    if len(parts) <= 1:
        # fallback: treat entire text as one sentence, but normalise whitespace
        return (re.sub(r"\s+", " ", stripped),)
    return tuple(re.sub(r"\s+", " ", p.strip()) for p in parts if p and p.strip())


def trim_text(text: str, *, max_words: int = 80, max_sentences: int = 3) -> str:
    """Clamp text to max_sentences and max_words without rewriting content."""
    candidate = _clean_string(text)
    if not candidate:
        return ""

    sentences = _split_sentences(candidate)
    if not sentences:
        return candidate

    collected: list[str] = []
    words_used = 0
    truncated = False

    for idx, sentence in enumerate(sentences):
        remaining_sentences = max_sentences - len(collected)
        if remaining_sentences <= 0:
            truncated = True
            break

        words = sentence.split()
        if not words:
            continue

        remaining_words = max_words - words_used
        if remaining_words <= 0:
            truncated = True
            break

        if len(words) <= remaining_words:
            collected.append(sentence)
            words_used += len(words)
        else:
            collected.append(" ".join(words[:remaining_words]))
            words_used += remaining_words
            truncated = True
            break

        if len(collected) >= max_sentences and idx + 1 < len(sentences):
            truncated = True
            break

    result = " ".join(collected).strip()
    if not result:
        return candidate[: max_words * 4].strip()

    if truncated and not result.endswith((".", "!", "?", "...")):
        result = result.rstrip(".") + "..."

    return result


def _strip_html(text: str) -> str:
    if not text:
        return ""
    without_tags = _TAG_RE.sub(" ", text)
    return re.sub(r"\s+", " ", html.unescape(without_tags)).strip()


def _normalise_limits(limits: Optional[Mapping[str, int]]) -> MutableMapping[str, int]:
    merged: MutableMapping[str, int] = dict(_DEFAULT_LIMITS)
    if limits:
        for key, value in limits.items():
            try:
                ivalue = int(value)
            except (TypeError, ValueError):
                continue
            if ivalue > 0:
                merged[key] = ivalue
    return merged


def _extract_paragraphs(body: str) -> list[str]:
    paragraphs: list[str] = []
    for match in _PARAGRAPH_RE.finditer(body):
        inner = _strip_html(match.group(1))
        if inner:
            paragraphs.append(inner)
    if paragraphs:
        return paragraphs

    # fallback: split by blank lines
    raw = [chunk.strip() for chunk in re.split(r"\n{2,}", body) if chunk.strip()]
    if not raw:
        normalised = _strip_html(body)
        return [normalised] if normalised else []
    return [ _strip_html(part) for part in raw if _strip_html(part) ]


def _rebuild_body(paragraphs: Iterable[str]) -> str:
    cleaned = []
    for para in paragraphs:
        snippet = _clean_string(para)
        if snippet:
            cleaned.append(f"<p>{html.escape(snippet)}</p>")
    return "".join(cleaned)


def clamp_article(article: SunArticle | Mapping[str, object], limits: Optional[Mapping[str, int]] = None) -> SunArticle:
    """Clamp headline/dek/body to configured limits while keeping structure sensible."""
    limits_map = _normalise_limits(limits)

    if not isinstance(article, SunArticle):
        article = SunArticle(**article)  # type: ignore[arg-type]

    headline = _clean_string(article.headline)[: limits_map["headline_max_chars"]].strip()
    dek = _clean_string(article.subheadline)[: limits_map["dek_max_chars"]].strip()

    body_original = article.body or ""
    plain_body = _strip_html(body_original)
    if not plain_body:
        plain_body = "We won't go there."  # safe fallback

    paragraphs = _extract_paragraphs(body_original) or [plain_body]

    total_words = 0
    clamped_paragraphs: list[str] = []

    for idx, para in enumerate(paragraphs):
        para_words_budget = limits_map["body_max_words"] - total_words
        if para_words_budget <= 0:
            break

        if idx == 0:
            max_para_sentences = limits_map["first_paragraph_max_sentences"]
            max_para_words = min(para_words_budget, limits_map["first_paragraph_max_words"])
        else:
            max_para_sentences = max(1, limits_map["body_max_sentences"] - len(clamped_paragraphs))
            max_para_words = para_words_budget

        trimmed = trim_text(
            para,
            max_words=max_para_words,
            max_sentences=max_para_sentences,
        )
        trimmed_words = len(trimmed.split())
        if not trimmed_words:
            continue
        clamped_paragraphs.append(trimmed)
        total_words += trimmed_words
        if total_words >= limits_map["body_max_words"]:
            break
        if len(clamped_paragraphs) >= limits_map["body_max_sentences"]:
            break

    if not clamped_paragraphs:
        clamped_paragraphs = [trim_text(plain_body, max_words=limits_map["body_max_words"], max_sentences=limits_map["body_max_sentences"])]

    rebuilt_body = _rebuild_body(clamped_paragraphs)

    # If no trimming happened (body lengths identical) keep the original body structure for fidelity
    if _strip_html(rebuilt_body) == plain_body:
        rebuilt_body = body_original

    return article.model_copy(update={
        "headline": headline or article.headline,
        "subheadline": dek or article.subheadline,
        "body": rebuilt_body,
    })


__all__ = ["trim_text", "clamp_article"]
