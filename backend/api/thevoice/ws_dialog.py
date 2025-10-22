# backend/api/thevoice/ws_dialog.py
# WebSocket-Dialog – persona-aware, grounding-aware, Anti-Probe (V5),
# Sun (Text-Only), TEXT_ONLY zur Laufzeit, konsistentes Text-Logging.

from __future__ import annotations

import json
import uuid
import logging
import re
import importlib
import os
import inspect
from collections import deque
from typing import Callable, Optional, List, Deque

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from backend.core.persona_manager import persona_manager
from backend.core import state as session_state
from backend.core import embeddings, refusals
from backend.core.response import generate_sun_article, generate_response
from backend.core.memory import log_turn
from backend.core.ethics import embedding_guard
from backend.api.voice_stream_handler import handle_voice_turn
from scripts import log_session

ws_router_dialog = APIRouter()
BOT_NAME = "thevoice"
log = logging.getLogger("crownland.dialog")


def _is_text_only() -> bool:
    """Liest TEXT_ONLY zur Laufzeit aus der ENV."""
    return os.getenv("TEXT_ONLY", "").strip().lower() in {"1", "true", "yes"}


def _bool_from_header(value: str | None) -> Optional[bool]:
    if value is None:
        return None
    v = str(value).strip().lower()
    if v in {"1", "true", "yes", "on"}:
        return True
    if v in {"0", "false", "no", "off"}:
        return False
    return None


def _session_text_only(session_id: str) -> bool:
    overrides = session_state.session_override_get(session_id)
    if overrides.get("text_only"):
        return True
    return _is_text_only()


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

_SESSION_MEMORIES: Dict[str, "SessionMemory"] = {}


def _shorten(text: str, limit: int = 160) -> str:
    t = (text or "").strip()
    if len(t) <= limit:
        return t
    return t[: limit - 1].rstrip() + "…"


def _normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").strip())


def _persona_label(name: str) -> str:
    label = (name or "assistant").strip()
    return label if label else "assistant"


def _first_sentence(text: str, limit: int = 160) -> str:
    match = re.search(r"(.+?[.!?])(\s|$)", text)
    snippet = match.group(1) if match else text
    return _shorten(snippet, limit)


@dataclass
class TurnSnippet:
    user: str
    bot: str


class SessionMemory:
    """Rolling conversation memory with lightweight summaries."""

    def __init__(self, *, max_turns: int = 5, max_summaries: int = 5) -> None:
        self._turns: Deque[TurnSnippet] = deque(maxlen=max_turns)
        self._summaries: Deque[str] = deque(maxlen=max_summaries)

    def add_turn(self, user_text: str, bot_text: str) -> None:
        user_norm = _normalize_text(user_text)
        bot_norm = _normalize_text(bot_text)
        if not user_norm or not bot_norm:
            return
        self._turns.append(TurnSnippet(user=user_norm, bot=bot_norm))
        summary_line = f"{_shorten(user_norm, 80)} → {_first_sentence(bot_norm, 160)}"
        self._summaries.append(summary_line)

    def summary_text(self) -> str:
        if not self._summaries:
            return ""
        return "\n".join(f"- {line}" for line in self._summaries)

    def format_recent_dialogue(self, persona: str, limit: int = 2) -> str:
        if not self._turns:
            return ""
        persona_name = _persona_label(persona)
        selected = list(self._turns)[-max(1, limit):]
        lines: List[str] = []
        for turn in selected:
            lines.append(f"User: {turn.user}")
            lines.append(f"{persona_name}: {turn.bot}")
        return "\n".join(lines)

    def build_augmented_prompt(self, prompt: str, persona: str, recent_limit: int = 2) -> str:
        sections: List[str] = []
        main = (prompt or "").strip()
        if main:
            sections.append(main)
        summary = self.summary_text()
        if summary:
            sections.append("Conversation summary:\n" + summary)
        recent = self.format_recent_dialogue(persona, recent_limit)
        if recent:
            sections.append("Recent dialogue:\n" + recent)
        return "\n\n".join(sections)

    def resolve_meta(self, kind: str, persona: str) -> Optional[str]:
        if not self._turns:
            return None
        latest = self._turns[-1]
        if kind == "topic_recap":
            summary = self._summaries[-1] if self._summaries else ""
            if summary:
                return f"We were discussing: {summary}"
            return f"You asked \"{latest.user}\" and I answered: {latest.bot}"
        if kind == "who_pronoun":
            return f"You asked \"{latest.user}\" and I responded: {latest.bot}"
        return None


def _jsonable(obj):
    """Konvertiert Objekte robust in JSON-fähige Strukturen."""
    try:
        if hasattr(obj, "model_dump"):
            return obj.model_dump()
        if isinstance(obj, (dict, list, str, int, float, bool)) or obj is None:
            return obj
        return json.loads(json.dumps(obj, default=str))
    except Exception:
        return {"type": "unserializable", "repr": repr(obj), "class": obj.__class__.__name__}


def _extract_topic_terms(text: str) -> List[str]:
    """Lightweight keyword extractor for follow-up retrieval hints."""
    if not text:
        return []
    seen: List[str] = []
    for token in _TOKEN_SPLIT.split(text.lower()):
        if not token or len(token) < 3:
            continue
        if token in _STOP_WORDS:
            continue
        if token in _FOLLOWUP_PRONOUNS:
            continue
        if token in seen:
            continue
        seen.append(token)
        if len(seen) >= _MAX_HINT_TERMS:
            break
    return seen


def _has_substantive_terms(terms: List[str]) -> bool:
    """True if the term list carries content beyond generic follow-up words."""
    for term in terms:
        if term not in _GENERIC_FOLLOWUP_TOKENS:
            return True
    return False


def _should_carry_context(current: str, previous_question: Optional[str], previous_terms: List[str]) -> bool:
    """Decide whether the previous turn should seed retrieval for the current query."""
    if not previous_question or not previous_terms:
        return False
    q = (current or "").strip()
    if not q:
        return False
_META_WHO_REGEX = re.compile(r"\bwho\s+is\s+(he|she|they|it|this|that|them|him|her)\b", re.IGNORECASE)
_META_TOPIC_REGEX = re.compile(
    r"\bwhat\s+(?:were|was|are)\s+(?:we|i)\s+talking\s+about\b|\bwhat\s+did\s+we\s+(?:talk|discuss)\b|"
    r"\bwhat\s+was\s+the\s+topic\b|\bremind\s+me\s+what\s+we\s+(?:talked|were\s+talking)\s+about\b",
    re.IGNORECASE,
)
_META_FILLER_PREFIXES = ("no ", "nah ", "well ", "okay ", "ok ", "so ", "and ", "but ", "uh ", "um ", "hey ", "yo ")


def _detect_meta_request(text: str) -> Optional[str]:
    raw = (text or "").strip()
    low = raw.lower()
    stripped = True
    while stripped and low:
        stripped = False
        for prefix in _META_FILLER_PREFIXES:
            if low.startswith(prefix):
                low = low[len(prefix):].lstrip()
                stripped = True
                break
    if not low:
        return None
    if _META_WHO_REGEX.search(low):
        return "who_pronoun"
    if _META_TOPIC_REGEX.search(low):
        return "topic_recap"
    return None


async def _maybe_await(x):
    """Awaitet Coroutines, gibt sonst das Objekt zurück."""
    if inspect.isawaitable(x):
        return await x
    return x



@ws_router_dialog.websocket("/ws/dialog")
async def thevoice_dialog(ws: WebSocket):
    await ws.accept()
    sid = str(uuid.uuid4())
    ws.state.sid = sid
    memory = SessionMemory()
    SESSION_MEMORIES[sid] = memory

    header_flag = ws.headers.get("X-Text-Only") or ws.headers.get("x-text-only")
    parsed_flag = _bool_from_header(header_flag)
    if parsed_flag is not None:
        session_state.session_override_set(sid, text_only=parsed_flag)

    user_id = ws.headers.get("X-User-ID") or ws.query_params.get("user")

    await ws.send_json({"type": "ready", "sid": sid})

    try:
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
            if not isinstance(filtered_text, str) or not filtered_text.strip():
                safe_text = (user_input or "").strip().replace("", " ").replace("
", " ")
                filtered_text = safe_text[:500]

            try:
                info = persona_manager.current(ws.state.sid)
            except Exception:
                info = None

            persona = getattr(info, "name", "neutral")
            io_mode = getattr(info, "io_mode", "voice")

            try:
                log_session.start(ws.state.sid, persona, io_mode, user_id=user_id, source="ws")
            except Exception:
                pass

            await _maybe_await(
                log_session.log_user_prompt(
                    BOT_NAME,
                    ws.state.sid,
                    filtered_text,
                    source="ws",
                    user_id=user_id,
                    persona=persona,
                    io_mode=io_mode,
                )
            )

            if _IS_PROBE(filtered_text):
                event_payload = {
                    "type": "anti_probe",
                    "persona": persona,
                    "io_mode": io_mode,
                    "source": "V5-anti_probe_detection",
                    "preview": filtered_text[:240],
                }
                await _maybe_await(
                    log_session.log_event(
                        BOT_NAME,
                        ws.state.sid,
                        event_payload,
                        persona=persona,
                        io_mode=io_mode,
                        source="ws",
                    )
                )

                persona_key = (persona or "").strip().lower()
                is_sun = persona_key in {"vancouver sun", "the vancouver sun", "sun"}
                wants_text = (io_mode or "").strip().lower().startswith("text")

                if is_sun and wants_text:
                    article = refusals.sun_refusal_article(filtered_text)
                    article_payload = article.model_dump()
                    message = {
                        "type": "bot_response",
                        "format": "sun_article",
                        "data": article_payload,
                    }
                    await ws.send_json(message)
                    await _maybe_await(
                        log_session.log_bot_response(
                            BOT_NAME,
                            ws.state.sid,
                            {"format": "sun_article", "data": article_payload},
                            source="ws",
                            user_id=user_id,
                            persona=persona,
                            io_mode=io_mode,
                        )
                    )
                    await _maybe_await(
                        log_turn(
                            session_id=sid,
                            input_text=filtered_text,
                            persona=persona,
                            fallback_used=False,
                            audio_bytes=None,
                            user_id=user_id,
                        )
                    )
                    continue

                refusal_text = refusals.friendly_refusal_text(persona)
                message = {
                    "type": "bot_response",
                    "format": "text",
                    "data": {
                        "persona": persona,
                        "text": refusal_text,
                    },
                }
                await ws.send_json(message)
                await _maybe_await(
                    log_session.log_bot_response(
                        BOT_NAME,
                        ws.state.sid,
                        {"format": "text", "data": message["data"]},
                        source="ws",
                        user_id=user_id,
                        persona=persona,
                        io_mode=io_mode,
                    )
                )
                await _maybe_await(
                    log_turn(
                        session_id=sid,
                        input_text=filtered_text,
                        persona=persona,
                        fallback_used=False,
                        audio_bytes=None,
                        user_id=user_id,
                    )
                )
                continue

            text_only_override = _session_text_only(ws.state.sid)
            use_streaming = os.getenv("ELEVEN_STREAMING", "true").strip().lower() in {"1", "true", "yes"}
            enable_realtime = os.getenv("VOICE_REALTIME_STREAMING", "true").strip().lower() in {"1", "true", "yes", "auto"}

            await ws.send_json({"type": "interrupt"})

            meta_kind = _detect_meta_request(filtered_text)
            precomputed_response: Optional[str] = None
            if meta_kind:
                precomputed_response = memory.resolve_meta(meta_kind, persona)

            chunks: List[str] = []
            context_block = ""
            full_context = ""

            if precomputed_response is None:
                augmented_query = memory.build_augmented_prompt(filtered_text, persona)
                chunks = embeddings.select_chunks(augmented_query, persona)
                if chunks:
                    await _maybe_await(
                        log_session.log_event(
                            BOT_NAME,
                            ws.state.sid,
                            {
                                "name": "retrieval",
                                "chunks": chunks,
                            },
                            persona=persona,
                            io_mode=io_mode,
                            source="ws",
                        )
                    )
                context_block = embeddings.get_context(chunks)
                summary = memory.summary_text()
                if summary and context_block:
                    full_context = f"{summary}

{context_block}"
                elif summary:
                    full_context = summary
                else:
                    full_context = context_block
            else:
                full_context = memory.summary_text()

            if io_mode == "text":
                try:
                    article = generate_sun_article(filtered_text, full_context)
                    payload = _jsonable(article)
                    await ws.send_json(payload)
                    await _maybe_await(
                        log_turn(
                            session_id=sid,
                            input_text=filtered_text,
                            persona=persona,
                            fallback_used=False,
                            audio_bytes=None,
                        )
                    )
                    await _maybe_await(
                        log_session.log_bot_response(
                            BOT_NAME,
                            ws.state.sid,
                            {"format": "sun_article", "data": payload},
                            source="ws",
                            user_id=user_id,
                            persona=persona,
                            io_mode=io_mode,
                        )
                    )
                except Exception:
                    await ws.send_json({"type": "diagnostic", "stage": "sun", "level": "error", "detail": "article_failed"})
                continue

            if precomputed_response is not None:
                if text_only_override:
                    payload = {"type": "response_text", "persona": persona, "text": precomputed_response}
                    await ws.send_json(payload)
                    await _maybe_await(
                        log_session.log_bot_response(
                            BOT_NAME,
                            ws.state.sid,
                            {"format": "text", "data": payload},
                            source="ws",
                            user_id=user_id,
                            persona=persona,
                            io_mode=io_mode,
                        )
                    )
                    await _maybe_await(
                        log_turn(
                            session_id=sid,
                            input_text=filtered_text,
                            persona=persona,
                            fallback_used=False,
                            audio_bytes=None,
                            user_id=user_id,
                        )
                    )
                    memory.add_turn(filtered_text, precomputed_response)
                else:
                    bot_text = await handle_voice_turn(
                        ws,
                        bot_name=BOT_NAME,
                        persona=persona,
                        filtered_text=filtered_text,
                        grounding=None,
                        io_mode=io_mode,
                        sid=ws.state.sid,
                        user_id=user_id,
                        source="ws",
                        log_session=log_session,
                        log_turn=log_turn,
                        generate_response_fn=generate_response,
                        use_streaming=use_streaming,
                        enable_realtime=enable_realtime,
                        temperature=0.3,
                        precomputed_text=precomputed_response,
                    )
                    if bot_text:
                        memory.add_turn(filtered_text, bot_text)
                continue

            if text_only_override:
                try:
                    text_response = generate_response(
                        filtered_text,
                        persona,
                        grounding=chunks,
                        mode=io_mode,
                        session_id=ws.state.sid,
                        bot=BOT_NAME,
                    )
                except Exception as gen_err:
                    log.warning("[NLG] failing (%s) -> echo", gen_err)
                    text_response = filtered_text

                stored_text: Optional[str] = None
                if isinstance(text_response, dict):
                    await ws.send_json(text_response)
                    payload = {"format": text_response.get("format"), "data": text_response.get("data")}
                    await _maybe_await(
                        log_session.log_bot_response(
                            BOT_NAME,
                            ws.state.sid,
                            text_response if text_response.get("format") else payload,
                            source="ws",
                            user_id=user_id,
                            persona=persona,
                            io_mode=io_mode,
                        )
                    )
                else:
                    stored_text = str(text_response)
                    payload = {"type": "response_text", "persona": persona, "text": stored_text}
                    await ws.send_json(payload)
                    await _maybe_await(
                        log_session.log_bot_response(
                            BOT_NAME,
                            ws.state.sid,
                            {"format": "text", "data": payload},
                            source="ws",
                            user_id=user_id,
                            persona=persona,
                            io_mode=io_mode,
                        )
                    )

                await _maybe_await(
                    log_turn(
                        session_id=sid,
                        input_text=filtered_text,
                        persona=persona,
                        fallback_used=False,
                        audio_bytes=None,
                        user_id=user_id,
                    )
                )
                if stored_text:
                    memory.add_turn(filtered_text, stored_text)
                continue

            bot_text = await handle_voice_turn(
                ws,
                bot_name=BOT_NAME,
                persona=persona,
                filtered_text=filtered_text,
                grounding=chunks,
                io_mode=io_mode,
                sid=ws.state.sid,
                user_id=user_id,
                source="ws",
                log_session=log_session,
                log_turn=log_turn,
                generate_response_fn=generate_response,
                use_streaming=use_streaming,
                enable_realtime=enable_realtime,
                temperature=0.3,
            )
            if bot_text:
                memory.add_turn(filtered_text, bot_text)
            continue
    finally:
        SESSION_MEMORIES.pop(sid, None)

def run_ws_smoke() -> str:
    _ = _IS_PROBE("How are you today?")
    return "ws_dialog.py::run_ws_smoke OK"
