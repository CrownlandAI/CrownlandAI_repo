from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from typing import Optional

from backend.core.asr.types import TranscriptionResult
from backend.core.asr.utils import convert_webm_to_wav

log = logging.getLogger("crownland.asr.local")

try:
    from faster_whisper import WhisperModel
except ImportError:  # pragma: no cover - optional dependency
    WhisperModel = None  # type: ignore[misc, assignment]

_MODEL: Optional["WhisperModel"] = None
_MODEL_LOCK = threading.Lock()


def _normalise_language(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    value = raw.strip().lower()
    if not value or value in {"auto", "detect"}:
        return None
    return value


def _language_hint() -> Optional[str]:
    local_pref = _normalise_language(os.getenv("LOCAL_WHISPER_LANGUAGE"))
    if local_pref is not None:
        return local_pref
    return _normalise_language(os.getenv("OPENAI_WHISPER_LANGUAGE"))


def _model_name() -> str:
    return os.getenv("LOCAL_WHISPER_MODEL", "small.en").strip() or "small.en"


def _compute_type(device: str) -> str:
    override = os.getenv("LOCAL_WHISPER_COMPUTE_TYPE")
    if override:
        return override.strip()
    if device == "cpu":
        return "int8"
    return "float16"


def _load_model() -> "WhisperModel":
    if WhisperModel is None:
        raise RuntimeError("faster-whisper is not installed; install it to enable local ASR fallback")

    global _MODEL
    if _MODEL is not None:
        return _MODEL

    device = os.getenv("LOCAL_WHISPER_DEVICE", "cpu").strip() or "cpu"
    compute_type = _compute_type(device)
    model_name = _model_name()

    with _MODEL_LOCK:
        if _MODEL is None:
            log.info("Loading local Whisper model %s (device=%s, compute=%s)", model_name, device, compute_type)
            _MODEL = WhisperModel(model_name, device=device, compute_type=compute_type)
    return _MODEL  # type: ignore[return-value]


def _transcribe_wav(path: str, *, language: Optional[str]) -> tuple[str, Optional[float]]:
    model = _load_model()
    kwargs = {
        "beam_size": int(os.getenv("LOCAL_WHISPER_BEAM_SIZE", "5") or "5"),
        "best_of": int(os.getenv("LOCAL_WHISPER_BEST_OF", "5") or "5"),
        "vad_filter": os.getenv("LOCAL_WHISPER_VAD", "true").strip().lower() in {"1", "true", "yes"},
    }
    if language:
        kwargs["language"] = language
    segments, info = model.transcribe(path, **kwargs)
    parts = []
    for segment in segments:
        text = getattr(segment, "text", "")
        if text:
            parts.append(str(text).strip())
    transcript = " ".join(part for part in parts if part).strip()
    duration = getattr(info, "duration", None)
    try:
        duration = float(duration) if duration is not None else None
    except (TypeError, ValueError):
        duration = None
    return transcript, duration


async def transcribe_webm(audio_bytes: bytes, *, session_id: str | None = None) -> TranscriptionResult:
    """
    Offline (CPU) Whisper fallback powered by faster-whisper.
    """

    started = time.perf_counter()
    language = _language_hint()
    wav_path = convert_webm_to_wav(audio_bytes)
    try:
        def _run() -> tuple[str, Optional[float], float]:
            compute_started = time.perf_counter()
            text, duration = _transcribe_wav(wav_path, language=language)
            compute_latency = time.perf_counter() - compute_started
            return text, duration, compute_latency

        text, duration, compute_latency = await asyncio.to_thread(_run)
    finally:
        try:
            os.remove(wav_path)
        except OSError:
            pass

    wall_latency = time.perf_counter() - started
    transcript = text.strip()
    log.debug(
        "[ASR] local whisper transcription complete (len=%s, duration=%.2fs, session=%s)",
        len(transcript),
        duration or -1.0,
        session_id or "n/a",
    )
    return TranscriptionResult(
        text=transcript,
        backend="local",
        model=_model_name(),
        duration_seconds=duration,
        chunk_count=1,
        byte_count=len(audio_bytes),
        latency_ms=int(wall_latency * 1000),
        api_latency_ms=int(compute_latency * 1000),
        cost_usd=0.0,
        source_format="wav",
        retries=0,
        extras={
            "session_id": session_id,
            "language": language,
            "device": os.getenv("LOCAL_WHISPER_DEVICE", "cpu").strip() or "cpu",
        },
    )
