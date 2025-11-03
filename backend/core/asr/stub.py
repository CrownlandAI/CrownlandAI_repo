from __future__ import annotations

from backend.core.asr.types import TranscriptionResult


async def transcribe_webm(audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
    """
    Development stub that returns a deterministic prompt.

    Parameters
    ----------
    _:
        Raw audio bytes (ignored).
    session_id:
        Optional session identifier (unused, but accepted for signature parity).
    """

    text = "What is the role of architecture in civic society?"
    return TranscriptionResult(
        text=text,
        backend="stub",
        model="stub",
        duration_seconds=None,
        chunk_count=1,
        byte_count=len(audio_bytes) if audio_bytes is not None else None,
        latency_ms=0,
        api_latency_ms=0,
        cost_usd=None,
        source_format=None,
        retries=0,
        extras={"session_id": session_id},
    )
