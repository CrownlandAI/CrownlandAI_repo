from __future__ import annotations

import asyncio
import logging
import os
import time
from typing import Any, Dict, List

try:  # optional dependency; fall back to stub/local when missing
    from openai import OpenAI  # type: ignore
except ImportError:  # pragma: no cover - dependency optional during tests
    OpenAI = None  # type: ignore[assignment]

from backend.core.asr.types import AudioChunk, TranscriptionResult
from backend.core.asr.utils import prepare_chunks
from backend.core.openai_utils import WhisperSettings, get_whisper_settings, openai_data_collection_headers

log = logging.getLogger("crownland.asr.openai")

_MAX_RETRIES = 3
_CLIENT: OpenAI | None = None
_SETTINGS: WhisperSettings | None = None
_WHISPER_USD_PER_MINUTE = float(os.getenv("WHISPER_USD_PER_MINUTE", "0.006") or 0.006)


def _settings() -> WhisperSettings:
    global _SETTINGS
    if _SETTINGS is None:
        _SETTINGS = get_whisper_settings()
    return _SETTINGS


def _client() -> OpenAI:
    global _CLIENT
    if OpenAI is None:  # pragma: no cover - runtime guard
        raise RuntimeError(
            "openai package is not installed; install `openai>=2.6` or configure ASR_BACKEND=stub/local"
        )
    if _CLIENT is None:
        headers = openai_data_collection_headers()
        _CLIENT = OpenAI(default_headers=headers or None)
    return _CLIENT


def _extract_transcript_payload(payload: Any) -> tuple[str, Dict[str, Any]]:
    """
    Normalise Whisper responses from the OpenAI SDK.

    The SDK may return plain strings (when `response_format="text"`),
    dataclasses (default JSON payload), or dictionaries. This helper
    reduces those variants to a stripped text string and lightweight
    diagnostics that we can surface in metrics/logs.
    """
    metadata: Dict[str, Any] = {}
    if payload is None:
        return "", metadata

    payload_type = type(payload).__name__
    metadata["response_type"] = payload_type

    if isinstance(payload, str):
        text = payload.strip()
        if text:
            metadata["text_source"] = "string"
        return text, metadata

    if isinstance(payload, dict):
        text = payload.get("text")
        if text is not None:
            metadata["text_source"] = "dict.text"
            return str(text).strip(), metadata
        return str(payload).strip(), metadata

    text = getattr(payload, "text", None)
    if text is not None:
        metadata["text_source"] = "attr.text"
        detected_language = getattr(payload, "language", None)
        if detected_language:
            metadata["detected_language"] = str(detected_language)
        segments = getattr(payload, "segments", None)
        if segments is not None:
            try:
                metadata["segment_count"] = len(segments)
            except TypeError:
                pass
        return str(text).strip(), metadata

    return str(payload).strip(), metadata


def _transcribe_chunk(
    chunk: AudioChunk, *, settings: WhisperSettings, index: int, total: int
) -> tuple[str, float, int, Dict[str, Any]]:
    backoff = 1.0
    for attempt in range(1, _MAX_RETRIES + 1):
        try:
            log.debug(
                "[ASR] whisper chunk %s/%s (%s, %.2fs) – attempt %s",
                index,
                total,
                chunk.mime_type,
                chunk.duration or -1.0,
                attempt,
            )
            params = {
                "model": settings.model,
                "file": (chunk.name, chunk.payload, chunk.mime_type),
                "timeout": settings.timeout_seconds,
            }
            if settings.language:
                params["language"] = settings.language
            request_started = time.perf_counter()
            result = _client().audio.transcriptions.create(**params)
            request_latency = time.perf_counter() - request_started
            text, metadata = _extract_transcript_payload(result)
            return text, request_latency, attempt - 1, metadata
        except Exception as exc:
            status = getattr(exc, "status_code", None) or getattr(getattr(exc, "response", None), "status_code", None)
            if status == 429 and attempt < _MAX_RETRIES:
                log.warning("[ASR] Whisper chunk %s/%s hit rate limit; retrying after %.1fs", index, total, backoff)
                time.sleep(backoff)
                backoff = min(backoff * 2, 8.0)
                continue
            log.error("[ASR] Whisper chunk %s/%s failed permanently: %s", index, total, exc, exc_info=True)
            raise


async def transcribe_webm(audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
    """
    Transcribe the provided WebM audio using OpenAI Whisper.

    Parameters
    ----------
    audio_bytes:
        Raw audio payload captured from the browser.
    session_id:
        Optional session identifier for logging context (currently unused in the request).
    """

    settings = _settings()
    chunks, encoding = prepare_chunks(audio_bytes, chunk_seconds=settings.chunk_seconds)
    log.debug(
        "[ASR] prepared %s Whisper chunk(s) via %s (session=%s)",
        len(chunks),
        encoding,
        session_id or "n/a",
    )

    pieces: List[str] = []
    retries = 0
    api_latency_s = 0.0
    started = time.perf_counter()
    total = len(chunks)
    chunk_metadata: List[Dict[str, Any]] = []
    for idx, chunk in enumerate(chunks, start=1):
        text, latency, chunk_retries, metadata = await asyncio.to_thread(
            _transcribe_chunk,
            chunk,
            settings=settings,
            index=idx,
            total=total,
        )
        api_latency_s += latency
        retries += chunk_retries
        if text:
            pieces.append(text.strip())
        if metadata:
            chunk_metadata.append(metadata)

    transcript = " ".join(part for part in pieces if part).strip()
    wall_latency_s = time.perf_counter() - started
    durations = [chunk.duration for chunk in chunks if chunk.duration]
    duration = float(sum(durations)) if durations else None
    cost = None
    if duration:
        minutes = duration / 60.0
        cost = round(minutes * _WHISPER_USD_PER_MINUTE, 6)
    log.debug("[ASR] transcription complete (len=%s, session=%s)", len(transcript), session_id or "n/a")
    return TranscriptionResult(
        text=transcript,
        backend="openai",
        model=settings.model,
        duration_seconds=duration,
        chunk_count=total,
        byte_count=len(audio_bytes),
        latency_ms=int(wall_latency_s * 1000),
        api_latency_ms=int(api_latency_s * 1000),
        cost_usd=cost,
        source_format=encoding,
        retries=retries,
        extras=_build_extras(settings=settings, session_id=session_id, chunk_metadata=chunk_metadata),
    )


def _build_extras(
    *,
    settings: WhisperSettings,
    session_id: str | None,
    chunk_metadata: List[Dict[str, Any]],
) -> Dict[str, Any]:
    extras: Dict[str, Any] = {
        "session_id": session_id,
        "language": settings.language,
    }

    if not chunk_metadata:
        return extras

    response_types = {meta.get("response_type") for meta in chunk_metadata if meta.get("response_type")}
    if response_types:
        extras["response_types"] = sorted(response_types)

    detected_languages = {meta.get("detected_language") for meta in chunk_metadata if meta.get("detected_language")}
    if detected_languages:
        extras["detected_languages"] = sorted(detected_languages)

    segment_total = sum(meta.get("segment_count", 0) for meta in chunk_metadata if isinstance(meta.get("segment_count"), int))
    if segment_total:
        extras["segment_count"] = segment_total

    text_sources = {meta.get("text_source") for meta in chunk_metadata if meta.get("text_source")}
    if text_sources:
        extras["text_sources"] = sorted(text_sources)

    return extras
