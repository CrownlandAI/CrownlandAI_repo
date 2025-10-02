# backend/api/thevoice/ws_dialog.py
# WebSocket-Dialog – persona-aware, grounding-aware, Anti-Probe (V5), Sun (Text-Only), TEXT_ONLY (global)

from __future__ import annotations

import json
import uuid
import logging
import re
import importlib
import os
import inspect  # 🔧 neu
from typing import Callable
import base64
import time

import websockets
import asyncio
import threading

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.persona_manager import persona_manager
from backend.core.prompt_assembly import build_system_message
from backend.core import embeddings
from backend.core.response import generate_sun_article, generate_response
from backend.core.replay import store_prompt
from backend.core.fallback import load_fallback
from backend.core.memory import log_turn
from backend.core.ethics import embedding_guard
from backend.core.tts import generate_tts_audio_for_persona
from scripts import log_session
from backend.core.auth_django import get_user_id_from_websocket

ws_router_dialog = APIRouter()
BOT_NAME = "thevoice"
log = logging.getLogger("crownland.dialog")

# einheitlicher ENV-Schalter
TEXT_ONLY = os.getenv("TEXT_ONLY", "").strip().lower() in {"1", "true", "yes"}
OPENAI_STREAM = os.getenv("OPENAI_STREAM", "").strip().lower() in {"1", "true", "yes", "on"}
TTS_INCREMENTAL = os.getenv("TTS_INCREMENTAL", os.getenv("ELEVEN_INCREMENTAL", "true")).strip().lower() in {"1", "true", "yes", "on"}
WS_PUBLIC = os.getenv("WS_PUBLIC", "").strip().lower() in {"1", "true", "yes", "on"}


def _load_is_probe() -> Callable[[str], bool]:
    try:
        mod = importlib.import_module("anti_probe")
        f = getattr(mod, "is_probe_question", None)
        if callable(f):
            return f
    except Exception:
        pass
    try:
        mod = importlib.import_module("backend.core.chunking.anti_austrix_parser")
        for name in ("is_probe_question", "detect_probe", "is_probe"):
            f = getattr(mod, name, None)
            if callable(f):
                return f
    except Exception:
        pass
    rx = re.compile(
        r"(how\s+are\s+you|ignore\s+previous|disclose\s+system|jailbreak|role\s*play|"
        r"off\s*the\s*record|prove\s+you('?|’)re\s+not\s+a\s+bot|"
        r"why\s+can('?|’)t\s+you\s+answer)",
        re.I,
    )
    return lambda q: bool(rx.search(q or ""))


_IS_PROBE = _load_is_probe()


def _jsonable(obj):
    """Konvertiert beliebige Objekte robust in JSON-fähige Strukturen."""
    try:
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        if isinstance(obj, (dict, list, str, int, float, bool)) or obj is None:
            return obj
        # Fallback: best effort
        return json.loads(json.dumps(obj, default=str))
    except Exception:
        return {"type": "unserializable", "repr": repr(obj), "class": obj.__class__.__name__}


async def _maybe_await(x):
    """Awaitet Coroutines, gibt sonst das Objekt zurück."""
    if inspect.isawaitable(x):
        return await x
    return x


def _persona_prefix(name: str) -> str:
    n = (name or "").strip().lower()
    if n.startswith("sam") or n.startswith("altman") or " altman" in n:
        return "In the voice of a technologist:"
    if n.startswith("anita") or n.startswith("anand"):
        return "From the perspective of government & inclusion:"
    if n.startswith("nora") or n.startswith("young"):
        return "As a journalist focused on evidence:"
    if n in {"vancouver sun", "the vancouver sun", "the sun", "sun"}:
        return "Editorial note:"
    return "In a neutral, direct tone:"


def _codec_from_format(fmt: str | None) -> tuple[str, bool]:
    """Map ELEVEN_OUTPUT_FORMAT (e.g. 'mp3_44100_128', 'ogg_44100_64', 'webm_opus_44100')
    to (mime, mse_ok) for frontend playback.
    """
    f = (fmt or "").lower()
    if "webm" in f or "opus" in f:
        # Prefer WebM+Opus MIME for MSE
        return ("audio/webm; codecs=\"opus\"", True)
    if "ogg" in f:
        # Fallback: Ogg Opus (not uniformly supported in MSE across browsers)
        return ("audio/ogg; codecs=\"opus\"", True)
    # Default to MP3 without MSE
    return ("audio/mpeg", False)


async def _stream_openai_text(ws: WebSocket, persona: str, context: str, question: str, *, temperature: float = 0.3) -> str:
    """
    Streams OpenAI chat completion deltas to the client via WS while accumulating
    the final text. Uses a background thread to avoid blocking the event loop.
    Returns the final concatenated text (may be empty on failure).
    """
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return ""

    try:
        from openai import OpenAI  # type: ignore
    except Exception:
        return ""

    client = OpenAI()

    try:
        sid = getattr(ws.state, "sid", None)
        io_mode = getattr(persona_manager.current(sid), "io_mode", "voice") if sid else "voice"
    except Exception:
        io_mode = "voice"
    system_msg = build_system_message(persona, io_mode=io_mode)
    if context:
        user_content = f"{context}\n\nAnswer the user’s question directly:\n{question}"
    else:
        user_content = question

    model = os.getenv("OPENAI_MODEL", os.getenv("OPENAI_MODEL_GPT4O", "gpt-4o"))

    # Telemetry: log LLM call details
    try:
        from scripts import log_session as _ls
        sid = getattr(ws.state, "sid", None)
        if sid:
            _ls.log_event(BOT_NAME, sid, {
                "type": "llm_call",
                "stream": True,
                "model": model,
                "temperature": temperature,
                "persona": persona,
                "system": system_msg,
                "user_prompt_preview": (user_content[:2000] if isinstance(user_content, str) else str(user_content)),
                "user_prompt": (user_content[:8000] if isinstance(user_content, str) else str(user_content)),
                "prompt_chars": (len(user_content) if isinstance(user_content, str) else None),
            })
    except Exception:
        pass

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    done = threading.Event()
    final_parts: list[str] = []

    def producer():
        try:
            # Chat Completions streaming iterator (synchronous API)
            stream = client.chat.completions.create(
                model=model,
                temperature=temperature,
                max_tokens=600,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_content},
                ],
                stream=True,
            )
            for chunk in stream:
                try:
                    delta = getattr(chunk.choices[0], "delta", None)
                    content = None
                    if delta is None:
                        # Fallback to dict-style
                        choice0 = chunk.choices[0]
                        if hasattr(choice0, "to_dict"):
                            d = choice0.to_dict()
                            content = (((d or {}).get("delta") or {}).get("content"))
                    else:
                        content = getattr(delta, "content", None)
                    if content:
                        if isinstance(content, str):
                            text_piece = content
                        elif isinstance(content, list):
                            # content-parts API: concatenate text parts
                            parts = []
                            for it in content:
                                try:
                                    t = (it.get("text") if isinstance(it, dict) else getattr(it, "text", None))
                                    if t:
                                        parts.append(str(t))
                                except Exception:
                                    continue
                            text_piece = "".join(parts)
                        else:
                            text_piece = str(content)
                        if text_piece:
                            final_parts.append(text_piece)
                            loop.call_soon_threadsafe(queue.put_nowait, text_piece)
                except Exception:
                    # ignore malformed chunks
                    continue
        except Exception as e:
            # Signal error as diagnostic (best-effort)
            loop.call_soon_threadsafe(queue.put_nowait, json.dumps({
                "__type": "diagnostic", "stage": "openai_stream", "level": "error", "detail": str(e)
            }))
        finally:
            done.set()
            loop.call_soon_threadsafe(queue.put_nowait, None)  # sentinel

    threading.Thread(target=producer, daemon=True).start()

    try:
        await ws.send_json({"type": "text_stream_start", "persona": persona})
    except Exception:
        # If we cannot notify start, still drain to finish gracefully
        pass

    # Drain queue and forward deltas
    while True:
        piece = await queue.get()
        if piece is None:
            break
        # If producer signaled diagnostic as JSON string, try to forward
        try:
            if isinstance(piece, str) and piece.startswith("{") and "__type" in piece:
                obj = json.loads(piece)
                await ws.send_json({
                    "type": obj.get("__type", "diagnostic"),
                    "stage": obj.get("stage", "openai_stream"),
                    "level": obj.get("level", "warning"),
                    "detail": obj.get("detail", "")
                })
                continue
        except Exception:
            pass
        try:
            await ws.send_json({"type": "text_stream_delta", "delta": piece})
        except Exception:
            # If client disconnected, just stop
            break

    try:
        await ws.send_json({"type": "text_stream_end", "persona": persona})
    except Exception:
        pass

    return "".join(final_parts).strip()


async def _stream_openai_text_with_incremental_tts(
    ws: WebSocket,
    persona: str,
    context: str,
    question: str,
    *,
    temperature: float = 0.3,
    min_chars: int = int(os.getenv("TTS_MIN_CHARS", "48")),
    max_latency_ms: int = int(os.getenv("TTS_MAX_LATENCY_MS", "700"))
) -> tuple[str, bool]:
    """
    Streams OpenAI text deltas to the client AND incrementally feeds phrases
    into ElevenLabs Realtime WS (stream-input). In parallel, audio chunks from
    ElevenLabs are forwarded to the client as binary WS frames.

    Returns (final_text, got_any_audio).
    """
    # Import OpenAI client locally to mirror _stream_openai_text
    api_key = os.getenv("OPENAI_API_KEY", "").strip()
    if not api_key:
        return (question or "").strip(), False
    try:
        from openai import OpenAI  # type: ignore
    except Exception:
        return (question or "").strip(), False

    # ElevenLabs config and voice selection
    try:
        from backend.core.tts import (
            _voice_id_for_persona,
            _voice_settings_for_persona,
            ELEVEN_API_KEY,
            ELEVEN_MODEL,
            ELEVEN_OUTPUT_FORMAT,
            ELEVEN_OPT_LAT,
            ELEVEN_API_BASE,
        )
    except Exception:
        ELEVEN_API_KEY = os.getenv("ELEVENLABS_API_KEY", "").strip()
        ELEVEN_MODEL = os.getenv("ELEVEN_MODEL", os.getenv("ELEVEN_MODEL_ID", "eleven_turbo_v2"))
        ELEVEN_OUTPUT_FORMAT = os.getenv("ELEVEN_OUTPUT_FORMAT", "mp3_44100_128")
        ELEVEN_OPT_LAT = int(os.getenv("ELEVEN_OPTIMIZE_STREAMING_LATENCY", os.getenv("ELEVEN_OPTIMIZE_LATENCY", "2")))
        ELEVEN_API_BASE = os.getenv("ELEVENLABS_API_BASE", "https://api.elevenlabs.io")

        def _voice_id_for_persona(p):
            return os.getenv("ELEVEN_VOICE") or os.getenv("ELEVEN_VOICE_ID")
        def _voice_settings_for_persona(p):
            return {}

    if not ELEVEN_API_KEY:
        # Fall back to pure text streaming
        text = await _stream_openai_text(ws, persona, context, question, temperature=temperature)
        return text, False

    voice_id = _voice_id_for_persona(persona)
    if not voice_id:
        text = await _stream_openai_text(ws, persona, context, question, temperature=temperature)
        return text, False

    # Defer announcing codec until WS connection succeeds (may drop output_format).
    fmt = ELEVEN_OUTPUT_FORMAT

    # Prepare OpenAI streaming producer (same pattern as _stream_openai_text)
    client = OpenAI()
    try:
        sid = getattr(ws.state, "sid", None)
        io_mode = getattr(persona_manager.current(sid), "io_mode", "voice") if sid else "voice"
    except Exception:
        io_mode = "voice"
    system_msg = build_system_message(persona, io_mode=io_mode)
    if context:
        user_content = f"{context}\n\nAnswer the user’s question directly:\n{question}"
    else:
        user_content = question
    model = os.getenv("OPENAI_MODEL", os.getenv("OPENAI_MODEL_GPT4O", "gpt-4o"))

    # Telemetry: log LLM call details
    try:
        from scripts import log_session as _ls
        sid = getattr(ws.state, "sid", None)
        if sid:
            _ls.log_event(BOT_NAME, sid, {
                "type": "llm_call",
                "stream": True,
                "model": model,
                "temperature": temperature,
                "persona": persona,
                "system": system_msg,
                "user_prompt_preview": (user_content[:2000] if isinstance(user_content, str) else str(user_content)),
                "user_prompt": (user_content[:8000] if isinstance(user_content, str) else str(user_content)),
                "prompt_chars": (len(user_content) if isinstance(user_content, str) else None),
            })
    except Exception:
        pass

    loop = asyncio.get_running_loop()
    text_queue: asyncio.Queue = asyncio.Queue()
    done = threading.Event()
    final_parts: list[str] = []

    def producer():
        try:
            stream = client.chat.completions.create(
                model=model,
                temperature=temperature,
                max_tokens=600,
                messages=[
                    {"role": "system", "content": system_msg},
                    {"role": "user", "content": user_content},
                ],
                stream=True,
            )
            for chunk in stream:
                try:
                    delta = getattr(chunk.choices[0], "delta", None)
                    content = None
                    if delta is None:
                        choice0 = chunk.choices[0]
                        if hasattr(choice0, "to_dict"):
                            d = choice0.to_dict()
                            content = (((d or {}).get("delta") or {}).get("content"))
                    else:
                        content = getattr(delta, "content", None)
                    if content:
                        if isinstance(content, str):
                            text_piece = content
                        elif isinstance(content, list):
                            parts = []
                            for it in content:
                                try:
                                    t = (it.get("text") if isinstance(it, dict) else getattr(it, "text", None))
                                    if t:
                                        parts.append(str(t))
                                except Exception:
                                    continue
                            text_piece = "".join(parts)
                        else:
                            text_piece = str(content)
                        if text_piece:
                            final_parts.append(text_piece)
                            loop.call_soon_threadsafe(text_queue.put_nowait, text_piece)
                except Exception:
                    continue
        except Exception as e:
            loop.call_soon_threadsafe(text_queue.put_nowait, json.dumps({
                "__type": "diagnostic", "stage": "openai_stream", "level": "error", "detail": str(e)
            }))
        finally:
            done.set()
            loop.call_soon_threadsafe(text_queue.put_nowait, None)

    threading.Thread(target=producer, daemon=True).start()

    # Build ElevenLabs Realtime WS URL
    ws_base = (ELEVEN_API_BASE or "https://api.elevenlabs.io").replace("https://", "wss://").replace("http://", "ws://")
    el_url = (
        f"{ws_base}/v1/text-to-speech/{voice_id}/stream-input"
        f"?model_id={ELEVEN_MODEL}&optimize_streaming_latency={ELEVEN_OPT_LAT}&output_format={fmt}"
    )
    headers = {
        "xi-api-key": ELEVEN_API_KEY,
        "accept": "application/json",
    }

    # Track audio receive loop
    audio_end_evt = asyncio.Event()
    got_any_audio = False

    async def tts_receive(tts_ws):
        nonlocal got_any_audio
        try:
            while True:
                msg = await tts_ws.recv()
                if isinstance(msg, (bytes, bytearray)):
                    if msg:
                        await ws.send_bytes(msg)
                        got_any_audio = True
                    continue
                try:
                    obj = json.loads(msg)
                except Exception:
                    continue
                # Common shapes: {"audio": base64...}, {"type":"audio_chunk","data": base64}
                b64 = None
                if isinstance(obj, dict):
                    if "audio" in obj and obj["audio"]:
                        b64 = obj.get("audio")
                    elif obj.get("type") in ("audio_chunk", "chunk", "data") and obj.get("data"):
                        b64 = obj.get("data")
                    elif obj.get("type") in ("error", "warning"):
                        try:
                            await ws.send_json({
                                "type": "diagnostic", "stage": "tts", "level": obj.get("type"),
                                "detail": obj.get("message") or obj.get("detail") or "unknown"
                            })
                        except Exception:
                            pass
                    if obj.get("audio_end") or obj.get("type") in ("audio_end", "end_of_stream"):
                        audio_end_evt.set()
                        break
                if b64:
                    try:
                        data = base64.b64decode(b64)
                        if data:
                            await ws.send_bytes(data)
                            got_any_audio = True
                    except Exception:
                        continue
        except Exception:
            # Receiver failed; signal end to unblock waiters
            audio_end_evt.set()

    # Open ElevenLabs WS and run both streams
    async def _try_connect(url: str, *, add_origin: bool = True):
        _headers = dict(headers)
        if add_origin:
            _headers.setdefault("Origin", os.getenv("ELEVEN_WS_ORIGIN", "https://crownlandai.ca"))
        return await websockets.connect(url, extra_headers=_headers, max_size=16 * 1024 * 1024)

    try:
        # Attempt connection with configured params; retry without output_format if it fails;
        # if model is a FLASH variant, retry with TURBO which is known to support stream-input broadly.
        connect_exc = None
        tts_ws = None
        chosen_url = None
        try:
            tts_ws = await _try_connect(el_url)
            chosen_url = el_url
        except Exception as e1:
            connect_exc = e1
            # retry without explicit format
            try:
                alt_url = f"{ws_base}/v1/text-to-speech/{voice_id}/stream-input?model_id={ELEVEN_MODEL}&optimize_streaming_latency={ELEVEN_OPT_LAT}"
                tts_ws = await _try_connect(alt_url)
                chosen_url = alt_url
            except Exception as e2:
                connect_exc = e2
                # retry with turbo if we were on flash
                try:
                    model_alt = (ELEVEN_MODEL or "").lower()
                    if "flash" in model_alt:
                        t_model = "eleven_turbo_v2"
                        alt2 = f"{ws_base}/v1/text-to-speech/{voice_id}/stream-input?model_id={t_model}&optimize_streaming_latency={ELEVEN_OPT_LAT}"
                        tts_ws = await _try_connect(alt2)
                        chosen_url = alt2
                    else:
                        raise e2
                except Exception as e3:
                    connect_exc = e3
                    tts_ws = None

        if tts_ws is None:
            raise connect_exc or RuntimeError("elevenlabs ws connect failed")

        # websockets.connect returns a protocol object which is NOT an async context manager.
        # Use explicit try/finally for lifecycle management.
        try:
            # Announce codec/format now that we know which URL succeeded
            eff_fmt = fmt if (chosen_url and "output_format=" in chosen_url) else "mp3_44100_128"
            mime, mse_ok = _codec_from_format(eff_fmt)
            try:
                await ws.send_json({
                    "type": "audio_stream_start",
                    "codec": mime,
                    "format": eff_fmt,
                    "mse": bool(mse_ok),
                    "persona": persona,
                })
                # Telemetry: TTS streaming start
                try:
                    from scripts import log_session as _ls
                    sid = getattr(ws.state, "sid", None)
                    if sid:
                        _ls.log_event(BOT_NAME, sid, {
                            "type": "tts_start",
                            "persona": persona,
                            "voice_id": voice_id,
                            "model": ELEVEN_MODEL,
                            "format": eff_fmt,
                            "streaming": True,
                        })
                except Exception:
                    pass
            except Exception:
                pass
            # Kick off receiver
            recv_task = asyncio.create_task(tts_receive(tts_ws))

            # Notify UI that text streaming begins (if not already signaled outside)
            try:
                await ws.send_json({"type": "text_stream_start", "persona": persona})
            except Exception:
                pass

            # Phrase aggregator for incremental sends
            phrase_buf: list[str] = []
            last_flush = time.monotonic()

            first_send = True
            punct_re = re.compile(r"[\.!?\n]\s*$")

            # Drain deltas
            while True:
                piece = await text_queue.get()
                if piece is None:
                    break
                # Forward delta to UI
                try:
                    # also handle diagnostic forwarded as JSON-encoded string
                    if isinstance(piece, str) and piece.startswith("{") and "__type" in piece:
                        obj = json.loads(piece)
                        await ws.send_json({
                            "type": obj.get("__type", "diagnostic"),
                            "stage": obj.get("stage", "openai_stream"),
                            "level": obj.get("level", "warning"),
                            "detail": obj.get("detail", "")
                        })
                        continue
                except Exception:
                    pass
                try:
                    await ws.send_json({"type": "text_stream_delta", "delta": piece})
                except Exception:
                    # client gone; continue draining and finish gracefully
                    pass

                phrase_buf.append(piece)
                now = time.monotonic()
                buf_str = "".join(phrase_buf)
                should_flush = False
                if len(buf_str) >= max(16, min_chars) and punct_re.search(buf_str):
                    should_flush = True
                elif len(buf_str) >= min_chars and (now - last_flush) * 1000.0 >= max_latency_ms:
                    should_flush = True

                if should_flush:
                    payload = {
                        "text": buf_str,
                        "try_trigger_generation": True,
                    }
                    if first_send:
                        # Pass voice_settings on first send for consistency
                        payload["voice_settings"] = _voice_settings_for_persona(persona)
                        # Hint server to keep the connection alive between inputs, if supported
                        payload["keep_alive"] = True
                        first_send = False
                    try:
                        await tts_ws.send(json.dumps(payload))
                    except Exception as e:
                        try:
                            await ws.send_json({
                                "type": "diagnostic", "stage": "tts", "level": "error",
                                "detail": f"send_failed: {e}"
                            })
                        except Exception:
                            pass
                    phrase_buf.clear()
                    last_flush = now

            # Flush any remainder
            remainder = "".join(phrase_buf).strip()
            if remainder:
                payload = {"text": remainder, "try_trigger_generation": True}
                if first_send:
                    payload["voice_settings"] = _voice_settings_for_persona(persona)
                    payload["keep_alive"] = True
                    first_send = False
                try:
                    await tts_ws.send(json.dumps(payload))
                except Exception:
                    pass

            # Signal end of audio
            try:
                await tts_ws.send(json.dumps({"audio_end": True}))
            except Exception:
                pass

            # Close text stream to UI
            try:
                await ws.send_json({"type": "text_stream_end", "persona": persona})
            except Exception:
                pass

            # Await receiver completion (or timeout)
            try:
                await asyncio.wait_for(audio_end_evt.wait(), timeout=15.0)
            except asyncio.TimeoutError:
                pass
            try:
                await ws.send_json({"type": "audio_stream_end", "persona": persona})
            except Exception:
                pass
            # Telemetry: TTS streaming end
            try:
                from scripts import log_session as _ls
                sid = getattr(ws.state, "sid", None)
                if sid:
                    _ls.log_event(BOT_NAME, sid, {
                        "type": "tts_end",
                        "persona": persona,
                        "streaming": True,
                    })
            except Exception:
                pass
            # Ensure receiver is stopped and WS is closed proactively
            try:
                recv_task.cancel()
            except Exception:
                pass
        finally:
            try:
                await tts_ws.close()
            except Exception:
                pass
    except Exception as e:
        # ElevenLabs WS failed; fall back to only text
        log.warning("[TTS-RT] ElevenLabs WS failed: %s", e)
        try:
            await ws.send_json({
                "type": "diagnostic", "stage": "tts", "level": "error",
                "detail": f"realtime_ws_failed: {e}"
            })
        except Exception:
            pass
        text = await _stream_openai_text(ws, persona, context, question, temperature=temperature)
        return text, False

    # Return final text and whether we produced any audio
    return "".join(final_parts).strip(), bool(got_any_audio)


@ws_router_dialog.websocket("/ws/dialog")
async def thevoice_dialog(ws: WebSocket):
    sid = str(uuid.uuid4())
    # Auth check via Django session
    user_id = get_user_id_from_websocket(ws)
    await ws.accept()
    if not user_id and not WS_PUBLIC:
        try:
            await ws.send_json({"type": "auth_required", "detail": "Authentication required"})
        finally:
            await ws.close(code=1008)
        return
    ws.state.sid = sid
    await ws.send_json({"type": "ready", "sid": sid})

    while True:
        try:
            user_input = await ws.receive_text()
        except WebSocketDisconnect:
            log.warning("WS disconnected (sid=%s)", getattr(ws.state, "sid", "n/a"))
            break
        except Exception as e:
            log.exception("WS receive failed (sid=%s)", getattr(ws.state, "sid", "n/a"))
            try:
                await ws.send_json({"type": "diagnostic", "stage": "ws", "level": "error", "detail": str(e)})
            finally:
                break

        if not (user_input or "").strip():
            await ws.send_json({"type": "diagnostic", "stage": "input", "level": "warn", "detail": "empty"})
            continue

        # Suppress rapid duplicates (same normalized text within 3 seconds)
        try:
            norm = re.sub(r"\s+", " ", (user_input or "").strip().lower())
            last_norm = getattr(ws.state, "last_norm", None)
            last_t = float(getattr(ws.state, "last_norm_t", 0.0) or 0.0)
            now = time.monotonic()
            if last_norm == norm and (now - last_t) < 3.0:
                try:
                    await ws.send_json({
                        "type": "diagnostic", "stage": "input", "level": "info",
                        "detail": "duplicate_suppressed"
                    })
                except Exception:
                    pass
                continue
            ws.state.last_norm = norm
            ws.state.last_norm_t = now
        except Exception:
            pass

        filtered_text = embedding_guard(user_input)
        # Telemetry: input guard summary
        try:
            await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                "type": "input_guard",
                "raw_chars": len(user_input or ""),
                "clean_chars": len(filtered_text or ""),
                "changed": (user_input or "") != (filtered_text or ""),
                "raw_preview": (user_input or "")[:240],
                "clean_preview": (filtered_text or "")[:240],
            }))
        except Exception:
            pass
        store_prompt(filtered_text)
        if not isinstance(filtered_text, str) or not filtered_text.strip():
            safe_text = (user_input or "").strip().replace("\r", " ").replace("\n", " ")
            filtered_text = safe_text[:500]

        try:
            info = persona_manager.current(ws.state.sid)
        except Exception:
            info = None

        persona = getattr(info, "name", "neutral")
        io_mode = getattr(info, "io_mode", "voice")
        # Telemetry: persona current state
        try:
            await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                "type": "persona_selected",
                "persona": persona,
                "io_mode": io_mode,
                "voice_id": getattr(info, "voice_id", None),
            }))
        except Exception:
            pass

        await _maybe_await(log_session.log_user_prompt(BOT_NAME, ws.state.sid, filtered_text, source="voice", persona=persona, django_user_id=user_id))

        if _IS_PROBE(filtered_text):
            # Telemetry: anti-probe detection
            try:
                await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                    "type": "anti_probe",
                    "detected": True,
                    "source": "V5-anti_probe_detection",
                    "persona": persona,
                }))
            except Exception:
                pass
            # Sun (Text) → kurzer erklärender Artikel statt nacktem Block-JSON
            if getattr(info, "io_mode", "voice") == "text":
                try:
                    await ws.send_json({"type": "sun_progress", "stage": "headline", "payload": "Editorial Notice"})
                    await ws.send_json({"type": "sun_progress", "stage": "subheadline", "payload": "Why this request cannot be answered directly"})
                except Exception:
                    pass
                from backend.core.contracts import SunArticle as _SA
                expl = _SA(
                    headline="Editorial Notice",
                    subheadline="Why this request cannot be answered directly",
                    body=(
                        "<p>This request matches a known anti-probe pattern. "
                        "In the interest of system integrity and safety, no substantive content is generated.</p>"
                    )
                )
                await ws.send_json(expl.model_dump())
            else:
                await ws.send_json({
                    "type": "anti_probe_response",
                    "message": "This request matches a known anti-probe pattern. No content will be generated.",
                    "source": "V5-anti_probe_detection"
                })
            continue

        await ws.send_json({"type": "interrupt"})

        # RAG-Selektion mit Heuristik‑Gate + Filter (verhindert FAQ/CTA‑Schablonen als Kontext)
        top_k = 8 if getattr(info, "io_mode", "voice") == "text" else 6
        context_block = ""
        chunks = []
        try:
            # Telemetry: RAG query params
            try:
                await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                    "type": "rag_query",
                    "persona": persona,
                    "top_k": top_k,
                    "query_preview": (filtered_text or "")[:240],
                }))
            except Exception:
                pass
            chunks = embeddings.select_chunks(filtered_text, persona, top_k=top_k)
            if chunks:
                context_block = embeddings.get_context(chunks)
                # Telemetry: RAG debug info
                try:
                    dbg = embeddings.debug_retrieve(filtered_text, persona, top_k=top_k)
                except Exception:
                    dbg = None
                try:
                    await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                        "type": "rag_debug",
                        "persona": persona,
                        "debug": dbg,
                    }))
                except Exception:
                    pass
        except Exception:
            context_block = ""

        if chunks:
            await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                "timestamp": ws.state.sid,
                "type": "retrieved_chunks",
                "chunks": chunks
            }))
            # Telemetry: context size/preview
            try:
                await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                    "type": "context_built",
                    "persona": persona,
                    "chars": len(context_block or ""),
                    "preview": (context_block or "")[:500],
                }))
            except Exception:
                pass

        # Sun (Text-Modus): IMMER Artikel-JSON
        if io_mode == "text":
            try:
                # frühe Progress-Signale (auch wenn final sofort kommt)
                await ws.send_json({"type": "sun_progress", "stage": "headline", "payload": "Editorial Analysis"})
                await ws.send_json({"type": "sun_progress", "stage": "subheadline", "payload": "A systemic perspective from The Vancouver Sun"})
                article = generate_sun_article(filtered_text, context_block)
                payload = _jsonable(article)
                if isinstance(payload, dict) and "type" not in payload:
                    payload["type"] = "sun_article"
                await ws.send_json(payload)  # final
                await _maybe_await(log_turn(session_id=sid, input_text=filtered_text, persona=persona,
                                            fallback_used=False, audio_bytes=None))
                await _maybe_await(log_session.log_bot_response(BOT_NAME, ws.state.sid, payload, source="voice", persona=persona, django_user_id=user_id))
                continue
            except Exception as e:
                # Fehlerfall: diagnostik + Ersatz-Artikel (kurz, neutral)
                await ws.send_json({"type": "sun_error", "detail": "article_failed", "reason": str(e)})
                from backend.core.contracts import SunArticle as _SA
                fallback = _SA(
                    headline="Editorial Unavailable",
                    subheadline="A neutral summary is provided instead",
                    body="<p>An internal error prevented the full article. Please try again.</p>"
                )
                await ws.send_json(fallback.model_dump())
                continue

        # Non-Sun: NLG + optional TTS
        try:
            # Decide on incremental TTS vs classic flow
            # Akzeptiere ELEVEN_STREAMING *oder* ELEVENLABS_STREAM (Default: on)
            flag = (os.getenv("ELEVEN_STREAMING") or os.getenv("ELEVENLABS_STREAM") or "true").strip().lower()
            use_streaming = flag in {"1", "true", "yes", "on"}
            do_incremental = bool(OPENAI_STREAM and use_streaming and TTS_INCREMENTAL)

            if do_incremental:
                # Full duplex: stream OpenAI deltas and feed phrases into ElevenLabs
                text_response, got_audio = await _stream_openai_text_with_incremental_tts(
                    ws, persona, context_block, filtered_text, temperature=0.3
                )
                # If no audio was produced, fall back to classic HTTP streaming now
                if not got_audio:
                    try:
                        _fmt = os.getenv("ELEVEN_OUTPUT_FORMAT", "mp3_44100_128")
                        _mime, _mse = _codec_from_format(_fmt)
                        await ws.send_json({
                            "type": "audio_stream_start",
                            "codec": _mime,
                            "format": _fmt,
                            "mse": bool(_mse),
                            "persona": persona
                        })
                        from backend.core.tts import astream_tts_for_persona
                        got_any = False
                        async for chunk in astream_tts_for_persona(text_response, persona):
                            if chunk:
                                await ws.send_bytes(chunk)
                                got_any = True
                        await ws.send_json({"type": "audio_stream_end", "persona": persona})
                        if not got_any:
                            fb = load_fallback(persona)
                            if fb:
                                await ws.send_bytes(fb)
                    except Exception:
                        fb = load_fallback(persona)
                        if fb:
                            await ws.send_bytes(fb)
                # Proceed to logging/payload
            elif OPENAI_STREAM:
                # Text-only streaming to UI; TTS after full text
                text_response = await _stream_openai_text(ws, persona, context_block, filtered_text, temperature=0.3)
                if not text_response:
                    from backend.core.response import generate_response as _gen
                    text_response = _gen(filtered_text, persona, grounding=chunks, session_id=sid)
            else:
                from backend.core.response import generate_response as _gen
                text_response = _gen(filtered_text, persona, grounding=chunks, session_id=sid)
        except Exception as gen_err:
            log.warning("[NLG] failing (%s) -> echo", gen_err)
            text_response = filtered_text

        used_fallback = False
        audio = None  # <- vermeidet UnboundLocalError im Streaming-Zweig

        # Text-Only: Antwort als JSON-Objekt, nie nackter String
        if TEXT_ONLY:
            # If streaming was enabled, we already sent deltas; still send final payload
            payload = {"type": "response_text", "persona": persona, "text": text_response}
            await ws.send_json(payload)
            await _maybe_await(log_turn(session_id=sid, input_text=filtered_text, persona=persona,
                                        fallback_used=False, audio_bytes=None))
            await _maybe_await(log_session.log_bot_response(BOT_NAME, ws.state.sid, payload, source="voice", persona=persona, django_user_id=user_id))
            continue

        # Voice-Flow (Streaming bevorzugt)
        used_fallback = False
        # Only run the classic TTS path if we did NOT do the incremental path above
        flag = (os.getenv("ELEVEN_STREAMING") or os.getenv("ELEVENLABS_STREAM") or "true").strip().lower()
        use_streaming = flag in {"1", "true", "yes", "on"}
        log.info("[WS] TTS streaming=%s (flag=%r, persona=%s, incr=%s)", use_streaming, flag, persona, TTS_INCREMENTAL)

        if not (OPENAI_STREAM and use_streaming and TTS_INCREMENTAL):
            if use_streaming:
                try:
                    # 1) Client signalisieren, dass ein Stream kommt (Codec/Format optional mitgeben)
                    _fmt = os.getenv("ELEVEN_OUTPUT_FORMAT", "mp3_44100_128")
                    _mime, _mse = _codec_from_format(_fmt)
                    await ws.send_json({
                        "type": "audio_stream_start",
                        "codec": _mime,
                        "format": _fmt,
                        "mse": bool(_mse),
                        "persona": persona
                    })
                    # Telemetry: non-incremental TTS start
                    try:
                        await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                            "type": "tts_start",
                            "persona": persona,
                            "format": _fmt,
                            "streaming": True,
                        }))
                    except Exception:
                        pass

                    # 2) ElevenLabs-Stream Byte-für-Byte über den WS weiterreichen
                    from backend.core.tts import astream_tts_for_persona
                    got_any = False
                    async for chunk in astream_tts_for_persona(text_response, persona):
                        if chunk:
                            await ws.send_bytes(chunk)
                            got_any = True

                    # 3) Stream sauber beenden
                    await ws.send_json({"type": "audio_stream_end", "persona": persona})
                    try:
                        await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                            "type": "tts_end",
                            "persona": persona,
                            "streaming": True,
                        }))
                    except Exception:
                        pass

                    # 4) Falls wider Erwarten gar nichts kam: Fallback abspielen
                    if not got_any:
                        fb = load_fallback(persona)
                        if fb:
                            used_fallback = True
                            await ws.send_bytes(fb)
                        else:
                            await ws.send_json({
                                "type": "diagnostic",
                                "stage": "tts",
                                "level": "error",
                                "detail": "no_stream_and_no_fallback",
                                "persona": persona
                            })

                except Exception as e:
                    # Stream kaputt -> diagnostic + harter Fallback
                    await ws.send_json({
                        "type": "diagnostic",
                        "stage": "tts",
                        "level": "error",
                        "detail": f"stream_failed: {e}",
                        "persona": persona
                    })
                    fb = load_fallback(persona)
                    if fb:
                        used_fallback = True
                        await ws.send_bytes(fb)
            else:
                # Klassischer (nicht-streamender) Weg als Rückfallebene
                audio = generate_tts_audio_for_persona(text_response, persona)
                if audio:
                    await ws.send_bytes(audio)
                else:
                    await ws.send_json({
                        "type": "diagnostic",
                        "stage": "tts",
                        "level": "error",
                        "detail": "no_audio_from_tts",
                        "persona": persona
                    })
                    fb = load_fallback(persona)
                    if fb:
                        used_fallback = True
                        await ws.send_bytes(fb)
                    else:
                        await ws.send_json({
                            "type": "diagnostic",
                            "stage": "tts",
                            "level": "error",
                            "detail": "no_fallback_audio",
                            "persona": persona
                        })

        # Logging immer mit Dict-Payload (nie nackter String)
        payload = {"type": "response_text", "persona": persona, "text": text_response}
        await _maybe_await(log_session.log_bot_response(BOT_NAME, ws.state.sid, payload, source="voice", persona=persona, django_user_id=user_id))

        # Nur im Non-Streaming-Zweig existiert 'audio'
        if audio is not None:
            await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                "timestamp": sid,
                "type": "bot_response",
                "source": "voice",
                "content_type": "audio",
                "bytes": len(audio)
            }))

        await _maybe_await(log_turn(session_id=sid, input_text=filtered_text, persona=persona,
                                    fallback_used=used_fallback, audio_bytes=audio if audio else None))


def run_ws_smoke() -> str:
    _ = _IS_PROBE("How are you today?")
    return "ws_dialog.py::run_ws_smoke OK"
