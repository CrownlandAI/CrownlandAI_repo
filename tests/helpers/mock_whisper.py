from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from backend.core.asr.types import TranscriptionResult


@dataclass
class WhisperCall:
    """Record of a mock Whisper transcription invocation."""

    session_id: Optional[str]
    byte_length: int
    payload: bytes = field(repr=False)


class MockWhisperRecorder:
    """
    Lightweight test double for `transcribe_audio`.

    Captures audio payloads passed in test scenarios while returning a
    deterministic `TranscriptionResult` so WebSocket flows can execute
    without hitting the real OpenAI Whisper endpoint.
    """

    def __init__(self, *, transcript: str = "mock transcript", backend: str = "mock-whisper") -> None:
        self.transcript = transcript
        self.backend = backend
        self.calls: List[WhisperCall] = []

    async def transcribe(self, audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
        """Simulate Whisper transcription and store the payload for assertions."""
        payload = bytes(audio_bytes or b"")
        self.calls.append(WhisperCall(session_id=session_id, byte_length=len(payload), payload=payload))
        duration_seconds = float(len(payload)) / 16000.0 if payload else None
        return TranscriptionResult(
            text=self.transcript,
            backend=self.backend,
            model="mock-1",
            duration_seconds=duration_seconds,
            chunk_count=1,
            byte_count=len(payload),
            latency_ms=42,
            api_latency_ms=40,
            cost_usd=0.0,
            source_format="webm",
            retries=0,
            extras={"mock": True},
        )

    def last_call(self) -> WhisperCall:
        if not self.calls:
            raise AssertionError("MockWhisperRecorder was not invoked.")
        return self.calls[-1]
