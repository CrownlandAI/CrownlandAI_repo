from __future__ import annotations

import io
import logging
import os
import shutil
import subprocess
import tempfile
import wave
from typing import List, Tuple, Optional

from .types import AudioChunk

log = logging.getLogger("crownland.asr.audio")

TARGET_SR = int(os.getenv("ASR_TARGET_SR", "16000") or "16000")
_MAX_CHUNK_BYTES = 24 * 1024 * 1024  # documented OpenAI upload limit is 25 MB


def _ffmpeg_path() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError("ffmpeg not found in PATH")
    return path


def _write_temp_bytes(suffix: str, data: bytes) -> str:
    fd, tmp = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
    except Exception:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise
    return tmp


def convert_webm_to_wav(audio_bytes: bytes) -> str:
    """
    Convert the incoming WebM/Opus payload to mono PCM WAV so we can chunk precisely.
    Returns the path to the temporary WAV file (caller must delete it).
    """
    src = _write_temp_bytes(".webm", audio_bytes)
    fd, dst = tempfile.mkstemp(suffix=".wav")
    os.close(fd)

    try:
        cmd = [
            _ffmpeg_path(),
            "-nostdin",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            src,
            "-ac",
            "1",
            "-ar",
            str(TARGET_SR),
            "-f",
            "wav",
            "-acodec",
            "pcm_s16le",
            dst,
        ]
        res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False)
        if res.returncode != 0:
            err = res.stderr.decode("utf-8", "ignore")
            raise RuntimeError(f"ffmpeg exited with {res.returncode}: {err.strip()}")
        if not os.path.exists(dst) or os.path.getsize(dst) < 1024:
            raise RuntimeError("ffmpeg produced an empty or tiny WAV file")
        return dst
    except Exception:
        try:
            os.remove(dst)
        except OSError:
            pass
        raise
    finally:
        try:
            os.remove(src)
        except OSError:
            pass


def _materialise_chunk(
    *,
    params,
    raw_frames: bytes,
    frame_bytes: int,
    index: int,
) -> Optional[AudioChunk]:
    """
    Encode raw PCM frames into a standalone WAV chunk and compute its duration.
    """
    if not raw_frames:
        return None

    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as out:
        out.setnchannels(params.nchannels)
        out.setsampwidth(params.sampwidth)
        out.setframerate(params.framerate)
        out.writeframes(raw_frames)

    payload = buffer.getvalue()
    frames_written = len(raw_frames) // frame_bytes if frame_bytes else 0
    duration = frames_written / float(params.framerate or TARGET_SR) if frames_written else None
    return AudioChunk(
        payload=payload,
        mime_type="audio/wav",
        name=f"chunk-{index}.wav",
        duration=duration,
    )


def split_wav(wav_path: str, chunk_seconds: int) -> List[AudioChunk]:
    """
    Split a WAV file into Whisper-ready chunks.

    If the file fits under the documented 25 MB upload limit we collapse it into a single
    chunk to avoid unnecessary transcription round-trips. Otherwise we fall back to
    time/size-based slicing that never exceeds the size cap.
    """
    file_size = os.path.getsize(wav_path)

    chunks: List[AudioChunk] = []
    with wave.open(wav_path, "rb") as src:
        params = src.getparams()
        frame_bytes = max(1, params.sampwidth * params.nchannels)
        frames_per_second = params.framerate or TARGET_SR
        total_frames = src.getnframes()

        if file_size <= _MAX_CHUNK_BYTES:
            src.rewind()
            full_chunk = _materialise_chunk(
                params=params,
                raw_frames=src.readframes(total_frames),
                frame_bytes=frame_bytes,
                index=1,
            )
            if full_chunk:
                log.debug(
                    "Whisper chunker coalesced WAV payload into a single request (%.1f MB)",
                    file_size / (1024 * 1024),
                )
                return [full_chunk]
            return chunks

        max_frames_by_size = max(1, _MAX_CHUNK_BYTES // frame_bytes)
        if chunk_seconds <= 0:
            frames_per_chunk = max_frames_by_size
            log.debug(
                "Chunk seconds <= 0 but payload exceeds limit (%.1f MB); slicing by size",
                file_size / (1024 * 1024),
            )
        else:
            frames_per_chunk = int(frames_per_second * chunk_seconds)
            frames_per_chunk = max(1, min(frames_per_chunk, max_frames_by_size))

        index = 0
        src.rewind()
        while True:
            raw = src.readframes(frames_per_chunk)
            if not raw:
                break
            index += 1
            chunk = _materialise_chunk(
                params=params,
                raw_frames=raw,
                frame_bytes=frame_bytes,
                index=index,
            )
            if chunk:
                chunks.append(chunk)

    return chunks


def prepare_chunks(audio_bytes: bytes, *, chunk_seconds: int) -> Tuple[List[AudioChunk], str]:
    """
    Convert audio bytes into Whisper-ready chunks.

    Returns a tuple of (chunks, source_format) where source_format indicates the codec
    used for the request payloads ("wav" or "webm").
    """
    try:
        wav_path = convert_webm_to_wav(audio_bytes)
    except Exception as exc:
        log.warning("Whisper chunk preparation failed (%s); falling back to raw WebM upload", exc)
        return ([AudioChunk(payload=audio_bytes, mime_type="audio/webm", name="chunk-1.webm")], "webm")

    try:
        chunks = split_wav(wav_path, chunk_seconds)
        if not chunks:
            log.warning("Whisper chunk preparation yielded no WAV chunks; reverting to raw WebM upload")
            return ([AudioChunk(payload=audio_bytes, mime_type="audio/webm", name="chunk-1.webm")], "webm")
        return chunks, "wav"
    finally:
        try:
            os.remove(wav_path)
        except OSError:
            pass
