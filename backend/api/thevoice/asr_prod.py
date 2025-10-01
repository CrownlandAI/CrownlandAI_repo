# backend/api/thevoice/asr_prod.py
from __future__ import annotations

import os
import asyncio
import logging
import shutil
import tempfile
import subprocess
from typing import Optional, Tuple

from faster_whisper import WhisperModel

log = logging.getLogger("crownland.asr")

# Konfig via ENV (optional)
ASR_MODEL = os.getenv("ASR_MODEL", "base.en")                 # z.B. "tiny.en", "base.en", "small", "large-v3"
ASR_DEVICE = os.getenv("ASR_DEVICE", "cpu")                   # "cpu" | "cuda"
ASR_COMPUTE = os.getenv("ASR_COMPUTE_TYPE", "int8")           # "int8" | "float32" | "float16" | "int8_float16"
ASR_CPU_THREADS = int(os.getenv("ASR_CPU_THREADS", str(os.cpu_count() or 0)))  # 0 = library default
ASR_NUM_WORKERS = int(os.getenv("ASR_NUM_WORKERS", "1"))
TARGET_SR = int(os.getenv("ASR_TARGET_SR", "16000"))
ASR_DUMP_DIR = os.getenv("ASR_DUMP_DIR")                        # z.B. "/tmp/asr_dumps" → behält Input-Datei

# Decode/Transcribe tuning (speed-first defaults)
ASR_LANGUAGE = os.getenv("ASR_LANGUAGE", "en").strip() or None  # Setze auf "en" um Language Detection zu überspringen
ASR_BEAM_SIZE = int(os.getenv("ASR_BEAM_SIZE", "1"))            # 1 = schnell, 5 = genauer
ASR_BEST_OF = int(os.getenv("ASR_BEST_OF", "1"))                # nur relevant beim Sampling
ASR_TEMPERATURE = float(os.getenv("ASR_TEMPERATURE", "0.0"))    # Einzelwert verhindert Temperature-Ladder
ASR_CRT = float(os.getenv("ASR_COMPRESSION_RATIO_THRESHOLD", "3.2"))  # höher -> weniger Retries
ASR_NO_SPEECH = float(os.getenv("ASR_NO_SPEECH_THRESHOLD", "0.6"))
ASR_CONDITION_ON_PREV = os.getenv("ASR_CONDITION_ON_PREV", "false").strip().lower() in {"1","true","yes"}
ASR_VAD = os.getenv("ASR_VAD", "true").strip().lower() in {"1","true","yes"}
ASR_VAD_MIN_SIL_MS = int(os.getenv("ASR_VAD_MIN_SIL_MS", "300"))

_MODEL: Optional[WhisperModel] = None


def _model() -> WhisperModel:
    global _MODEL
    if _MODEL is None:
        log.info("[ASR] loading Whisper model=%s device=%s compute=%s threads=%s workers=%s",
                 ASR_MODEL, ASR_DEVICE, ASR_COMPUTE, ASR_CPU_THREADS, ASR_NUM_WORKERS)
        _MODEL = WhisperModel(
            ASR_MODEL,
            device=ASR_DEVICE,
            compute_type=ASR_COMPUTE,
            cpu_threads=ASR_CPU_THREADS,
            num_workers=ASR_NUM_WORKERS,
        )
    return _MODEL


def _ffmpeg() -> str:
    p = shutil.which("ffmpeg")
    if not p:
        raise RuntimeError("ffmpeg not found in PATH")
    return p


def _write_temp_bytes(suffix: str, data: bytes) -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(data)
    except Exception:
        try:
            os.remove(path)
        except Exception:
            pass
        raise
    return path


def _convert_to_wav(input_bytes: bytes) -> str:
    inf = _write_temp_bytes(".webm", input_bytes)  # der Suffix ist unkritisch; ffmpeg sniffed Header
    outf_fd, outf = tempfile.mkstemp(suffix=".wav")
    os.close(outf_fd)

    # optional dumpen
    if ASR_DUMP_DIR:
        try:
            os.makedirs(ASR_DUMP_DIR, exist_ok=True)
            with open(os.path.join(ASR_DUMP_DIR, "last_input.webm"), "wb") as d:
                d.write(input_bytes)
        except Exception:
            pass

    try:
        cmd = [
            _ffmpeg(),
            "-nostdin", "-hide_banner", "-loglevel", "error",
            "-y",
            "-i", inf,
            "-ac", "1", "-ar", str(TARGET_SR),
            "-f", "wav",
            "-acodec", "pcm_s16le",
            outf
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", "ignore")
            raise RuntimeError(f"ffmpeg failed (rc={res.returncode}): {err}")

        if not os.path.exists(outf) or os.path.getsize(outf) < 1024:
            raise RuntimeError(f"ffmpeg produced too small/invalid WAV at {outf}")

        return outf
    finally:
        # Input nur behalten, wenn Dump aktiv
        if not ASR_DUMP_DIR:
            try:
                os.remove(inf)
            except Exception:
                pass


def _transcribe_wav_sync(wav_path: str) -> Tuple[str, float]:
    segments, info = _model().transcribe(
        wav_path,
        language=ASR_LANGUAGE,
        beam_size=ASR_BEAM_SIZE,
        best_of=ASR_BEST_OF,
        vad_filter=ASR_VAD,
        vad_parameters={"min_silence_duration_ms": ASR_VAD_MIN_SIL_MS},
        temperature=ASR_TEMPERATURE,
        compression_ratio_threshold=ASR_CRT,
        no_speech_threshold=ASR_NO_SPEECH,
        condition_on_previous_text=ASR_CONDITION_ON_PREV,
        task="transcribe",
    )
    text = "".join(seg.text for seg in segments).strip()
    return text, getattr(info, "duration", 0.0) or 0.0


async def transcribe_webm(audio_bytes: bytes) -> str:
    wav_path = None
    try:
        wav_path = _convert_to_wav(audio_bytes)
        text, dur = await asyncio.to_thread(_transcribe_wav_sync, wav_path)
        log.debug("[ASR] ok (dur≈%.2fs, path=%s)", dur, wav_path)
        return text
    finally:
        if wav_path:
            try:
                os.remove(wav_path)
            except Exception:
                pass
