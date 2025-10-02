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
import asyncio
import threading

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.persona_manager import persona_manager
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
    if n.startswith("sam"):
        return "In the voice of a technologist:"
    if n.startswith("anita"):
        return "From the perspective of government & inclusion:"
    if n.startswith("nora"):
        return "As a journalist focused on evidence:"
    if n in {"vancouver sun", "the vancouver sun", "the sun", "sun"}:
        return "Editorial note:"
    return "In a neutral, direct tone:"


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

    system_msg = _persona_prefix(persona)
    if context:
        user_content = f"{context}\n\nAnswer the user’s question directly:\n{question}"
    else:
        user_content = question

    model = os.getenv("OPENAI_MODEL", os.getenv("OPENAI_MODEL_GPT4O", "gpt-4o"))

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


@ws_router_dialog.websocket("/ws/dialog")
async def thevoice_dialog(ws: WebSocket):
    sid = str(uuid.uuid4())
    # Auth check via Django session
    user_id = get_user_id_from_websocket(ws)
    await ws.accept()
    if not user_id:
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

        filtered_text = embedding_guard(user_input)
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

        await _maybe_await(log_session.log_user_prompt(BOT_NAME, ws.state.sid, filtered_text, source="voice", persona=persona, django_user_id=user_id))

        if _IS_PROBE(filtered_text):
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

        # RAG-Selektion mit top_k abhängig vom IO-Modus
        top_k = 8 if getattr(info, "io_mode", "voice") == "text" else 6
        chunks = embeddings.select_chunks(filtered_text, persona, top_k=top_k)
        context_block = embeddings.get_context(chunks)

        if chunks:
            await _maybe_await(log_session.log_event(BOT_NAME, ws.state.sid, {
                "timestamp": ws.state.sid,
                "type": "retrieved_chunks",
                "chunks": chunks
            }))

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
            if OPENAI_STREAM:
                # Stream deltas to client while building the final text.
                text_response = await _stream_openai_text(ws, persona, context_block, filtered_text, temperature=0.3)
                if not text_response:
                    # Fallback to non-streaming generation if stream failed/disabled
                    from backend.core.response import generate_response as _gen
                    text_response = _gen(filtered_text, persona, grounding=chunks)
            else:
                from backend.core.response import generate_response as _gen
                text_response = _gen(filtered_text, persona, grounding=chunks)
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
        # Akzeptiere ELEVEN_STREAMING *oder* ELEVENLABS_STREAM (Default: on)
        flag = (os.getenv("ELEVEN_STREAMING") or os.getenv("ELEVENLABS_STREAM") or "true").strip().lower()
        use_streaming = flag in {"1", "true", "yes", "on"}
        log.info("[WS] TTS streaming=%s (flag=%r, persona=%s)", use_streaming, flag, persona)

        if use_streaming:
            try:
                # 1) Client signalisieren, dass ein Stream kommt (Codec/Format optional mitgeben)
                await ws.send_json({
                    "type": "audio_stream_start",
                    "codec": "audio/mpeg",
                    "format": os.getenv("ELEVEN_OUTPUT_FORMAT", "mp3_44100_128"),
                    "persona": persona
                })

                # 2) ElevenLabs-Stream Byte-für-Byte über den WS weiterreichen
                from backend.core.tts import astream_tts_for_persona
                got_any = False
                async for chunk in astream_tts_for_persona(text_response, persona):
                    if chunk:
                        await ws.send_bytes(chunk)
                        got_any = True

                # 3) Stream sauber beenden
                await ws.send_json({"type": "audio_stream_end", "persona": persona})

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
