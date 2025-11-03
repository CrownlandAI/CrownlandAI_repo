from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Dict, Optional


@dataclass(frozen=True)
class AudioChunk:
    """
    Prepared audio payload ready for ASR backends.

    The same structure is shared across remote (OpenAI) and local
    transcription implementations so we can collect comparable metrics.
    """

    payload: bytes
    mime_type: str
    name: str
    duration: Optional[float] = None


@dataclass(frozen=True)
class TranscriptionResult:
    """
    Normalised transcription metadata returned by every ASR backend.

    Attributes
    ----------
    text:
        Final transcript returned by the backend (empty string on failure).
    backend:
        Identifier of the backend that produced the transcript (e.g. "openai", "local").
    model:
        Backend-specific model identifier, if known.
    duration_seconds:
        Approximated audio duration that was processed. May be `None` when unknown.
    chunk_count:
        Count of audio chunks that were submitted to the backend.
    byte_count:
        Total bytes of the raw audio payload.
    latency_ms:
        End-to-end wall clock latency (including conversions & retries).
    api_latency_ms:
        Time spent waiting on external APIs (sum across chunks, excludes preprocessing).
    cost_usd:
        Estimated usage cost in USD. `None` when the backend does not expose cost data.
    source_format:
        Codec used for the request payloads (e.g. "wav", "webm").
    retries:
        Number of retry attempts performed by the backend.
    extras:
        Backend-specific debug or diagnostic payload (optional).
    """

    text: str
    backend: str
    model: Optional[str] = None
    duration_seconds: Optional[float] = None
    chunk_count: int = 0
    byte_count: Optional[int] = None
    latency_ms: int = 0
    api_latency_ms: int = 0
    cost_usd: Optional[float] = None
    source_format: Optional[str] = None
    retries: int = 0
    extras: Dict[str, Any] = field(default_factory=dict)

    def text_preview(self, limit: int = 240) -> str:
        """Return a shortened preview of the transcript for logging."""
        snippet = (self.text or "").strip()
        if len(snippet) <= limit:
            return snippet
        return snippet[: limit - 1].rstrip() + "…"
