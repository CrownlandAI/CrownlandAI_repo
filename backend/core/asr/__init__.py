from __future__ import annotations

import logging
from typing import Dict, Protocol

from backend.core import metrics as core_metrics
from backend.core.asr import local_whisper, openai_whisper, stub
from backend.core.paths import ASR_BACKEND
from backend.core.asr.types import TranscriptionResult

log = logging.getLogger("crownland.asr")


class ASRBackend(Protocol):
    """Minimal interface for audio transcription backends."""

    name: str

    async def transcribe(self, audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult: ...


_BACKEND_CACHE: Dict[str, ASRBackend] = {}
_ALIASES = {
    "": "openai",
    "prod": "openai",
    "openai": "openai",
    "openai_whisper": "openai",
    "whisper": "openai",
    "stub": "stub",
    "dev": "stub",
    "local": "local",
    "local_whisper": "local",
    "cpu": "local",
    "fallback": "local",
}


def _normalise_backend(raw: str | None) -> str:
    key = (raw or "").strip().lower()
    mapped = _ALIASES.get(key)
    if mapped:
        return mapped
    log.warning("Unknown ASR_BACKEND %r; defaulting to OpenAI Whisper", raw)
    return "openai"


class _OpenAIWhisperBackend:
    name = "openai"

    async def transcribe(self, audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
        return await openai_whisper.transcribe_webm(audio_bytes, session_id=session_id)


class _StubBackend:
    name = "stub"

    async def transcribe(self, audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
        return await stub.transcribe_webm(audio_bytes, session_id=session_id)


class _LocalWhisperBackend:
    name = "local"

    async def transcribe(self, audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
        return await local_whisper.transcribe_webm(audio_bytes, session_id=session_id)


def _ensure_backend(name: str) -> ASRBackend:
    backend = _BACKEND_CACHE.get(name)
    if backend:
        return backend
    if name == "stub":
        backend = _StubBackend()
    elif name == "local":
        backend = _LocalWhisperBackend()
    else:
        backend = _OpenAIWhisperBackend()
    _BACKEND_CACHE[name] = backend
    return backend


def get_active_backend_name() -> str:
    """Return the configured primary ASR backend name (normalised)."""
    return _normalise_backend(ASR_BACKEND)


async def transcribe_audio(audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
    """
    Transcribe bytes using the configured backend, falling back to local/stub implementations on failure.
    """

    primary_name = get_active_backend_name()
    primary = _ensure_backend(primary_name)
    try:
        log.debug("ASR primary backend: %s (session=%s)", primary.name, session_id or "n/a")
    except Exception as exc:
        # Should not occur, but guard against cache initialisation errors
        log.error("Failed to initialise ASR backend %s: %s", primary_name, exc, exc_info=True)
        raise

    candidates = [primary.name]
    if primary.name != "local":
        candidates.append("local")
    if primary.name != "stub":
        candidates.append("stub")

    last_exc: Exception | None = None
    for idx, backend_name in enumerate(candidates, start=1):
        backend = _ensure_backend(backend_name)
        if idx > 1:
            log.warning("Falling back to ASR backend %s (session=%s)", backend.name, session_id or "n/a")
        try:
            result = await backend.transcribe(audio_bytes, session_id=session_id)
            core_metrics.observe_asr_success(
                backend=result.backend or backend.name,
                model=result.model,
                latency_ms=result.latency_ms,
                api_latency_ms=result.api_latency_ms,
                duration_seconds=result.duration_seconds,
                cost_usd=result.cost_usd,
                retries=result.retries,
            )
            return result
        except Exception as exc:
            last_exc = exc
            log.error("ASR backend %s failed: %s", backend.name, exc, exc_info=True)
            reason = getattr(exc, "status_code", None)
            if reason:
                reason_label = f"status_{reason}"
            else:
                reason_label = exc.__class__.__name__
            core_metrics.observe_asr_failure(backend=backend.name, model=None, reason=reason_label)
            continue

    assert last_exc is not None  # safety: there must be a failure when we reach this point
    raise last_exc
