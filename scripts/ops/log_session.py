"""
scripts/ops/log_session.py

Unified, append-only JSONL session logging for The Voice.

Goals (Phase 1):
- Single source of truth for session IDs and file paths
- One file per session under a date directory
- Full payloads for prompts and responses
- Optional Django bridge telemetry in best-effort mode

API (backwards compatible):
- start(session_id, persona, io_mode, user_id?, source?)
- log_user_prompt(session_id, text, meta={...}) OR legacy log_user_prompt(bot, session_id, ...)
- log_bot_response(session_id, payload, meta={...}) OR legacy log_bot_response(bot, session_id, ...)
- log_event(session_id, payload={...}, meta={...}) OR legacy log_event(bot, session_id, payload)
- extract_session_id(request|ws)
"""

from __future__ import annotations

import os
import re
import json
import uuid
import asyncio
import threading
from concurrent.futures import Future, ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Tuple

try:
    from backend.core.paths import SESSIONS_ROOT
except Exception:
    VAR_ROOT = Path(os.getenv("CROWN_VAR_ROOT", "var"))
    SESSIONS_ROOT = VAR_ROOT / "sessions"

BOT_NAME = (os.getenv("BOT_NAME", "thevoice") or "thevoice").strip().lower()
env_override = os.getenv("SESSION_LOG_ROOT")
_SESSION_ROOT_OVERRIDE = Path(env_override).expanduser() if env_override else None
try:
    SESSIONS_ROOT = SESSIONS_ROOT.resolve()
except Exception:
    pass
SESSIONS_ROOT.mkdir(parents=True, exist_ok=True)


def _session_root(bot: str) -> Path:
    """Return the session root for a bot, respecting optional override."""
    normalized = (bot or BOT_NAME or "thevoice").strip().lower() or "thevoice"
    if _SESSION_ROOT_OVERRIDE:
        root = _SESSION_ROOT_OVERRIDE / normalized
    else:
        root = SESSIONS_ROOT / normalized
    try:
        root = root.resolve()
    except Exception:
        pass
    try:
        root.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return root


# In-process cache: (bot, session_id) -> absolute file path
_SESSION_FILE: dict[tuple[str, str], Path] = {}
_EXECUTOR: ThreadPoolExecutor | None = None
_PENDING: set[Future] = set()
_EXECUTOR_LOCK = threading.Lock()
_PENDING_LOCK = threading.Lock()

_SID_RX = re.compile(r"^[A-Za-z0-9_\-:.]{8,64}$")
_WHISPER_USD_PER_MINUTE = float(os.getenv("WHISPER_USD_PER_MINUTE", "0.006") or 0.006)
try:
    _WHISPER_CHUNK_SECONDS = int(os.getenv("WHISPER_CHUNK_SECONDS", "18") or 18)
except ValueError:
    _WHISPER_CHUNK_SECONDS = 18
try:
    _LATENCY_FIRST_TOKEN_TARGET_MS = int(os.getenv("LATENCY_FIRST_TOKEN_TARGET_MS", "1500") or 1500)
except ValueError:
    _LATENCY_FIRST_TOKEN_TARGET_MS = 1500
try:
    _LATENCY_TOTAL_TARGET_MS = int(os.getenv("LATENCY_TOTAL_TARGET_MS", "9000") or 9000)
except ValueError:
    _LATENCY_TOTAL_TARGET_MS = 9000


def _utc_now_iso() -> str:
    # ISO8601 with milliseconds + Z suffix
    return datetime.utcnow().replace(tzinfo=timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _date_dir(bot: str, dt: Optional[datetime] = None) -> Path:
    d = (dt or datetime.utcnow()).date().isoformat()
    p = _session_root(bot) / d
    p.mkdir(parents=True, exist_ok=True)
    return p


def _file_name_for(dt: datetime, session_id: str) -> str:
    stamp = dt.strftime("%Y%m%d_%H%M%S")
    safe_sid = "".join(ch for ch in session_id if ch.isalnum() or ch in ("-", "_", ":", "."))
    return f"{stamp}__{safe_sid}.jsonl"


def _resolve_or_discover_path(session_id: str, bot: str) -> Path:
    key = (bot, session_id)
    p = _SESSION_FILE.get(key)
    if p and p.exists():
        return p
    # Discover latest file for this session id across date dirs
    try:
        latest: Optional[Tuple[float, Path]] = None
        root = _session_root(bot)
        for d in root.iterdir():
            if not d.is_dir():
                continue
            for f in d.glob(f"*__{session_id}.jsonl"):
                mt = f.stat().st_mtime
                if (latest is None) or (mt > latest[0]):
                    latest = (mt, f)
        if latest:
            _SESSION_FILE[key] = latest[1]
            return latest[1]
    except Exception:
        pass
    # Fallback: create a new file using current time
    now = datetime.utcnow()
    fp = _date_dir(bot, now) / _file_name_for(now, session_id)
    _SESSION_FILE[key] = fp
    return fp


def find_existing_session_path(session_id: str, *, bot: Optional[str] = None) -> Optional[Path]:
    """Return the most recent existing JSONL file for the session id, if any."""
    if not session_id:
        return None

    bot_name = (bot or BOT_NAME).strip().lower() or BOT_NAME
    cached = _SESSION_FILE.get((bot_name, session_id))
    if cached and cached.exists():  # pragma: no cover - cache hit
        return cached

    roots = [bot_name]
    # Also look in the default bot root in case legacy logs exist there
    if BOT_NAME not in roots:
        roots.append(BOT_NAME)
    seen: set[str] = set()
    latest: Optional[Tuple[float, Path]] = None
    for root_bot in roots:
        try:
            root = _session_root(root_bot)
        except Exception:
            continue
        root_key = str(root.resolve()) if hasattr(root, "resolve") else str(root)
        if root_key in seen:
            continue
        seen.add(root_key)
        try:
            for d in root.iterdir():
                if not d.is_dir():
                    continue
                for f in d.glob(f"*__{session_id}.jsonl"):
                    try:
                        mt = f.stat().st_mtime
                    except OSError:
                        continue
                    if (latest is None) or (mt > latest[0]):
                        latest = (mt, f)
        except Exception:
            continue

    if latest:
        _SESSION_FILE[(bot_name, session_id)] = latest[1]
        return latest[1]
    return None


def extract_session_id(req_or_ws: Any) -> str:
    r"""
    Best-effort extraction:
    1) Header X-Session-ID
    2) Django session cookie (sessionid)
    3) UUIDv4 fallback

    Validates against ^[A-Za-z0-9_\-:.]{8,64}$; otherwise falls back to UUIDv4.
    """
    sid: Optional[str] = None

    # 1) Header
    try:
        headers = getattr(req_or_ws, "headers", None) or {}
        get = headers.get if callable(getattr(headers, "get", None)) else (lambda _k, _d=None: None)
        sid = get("X-Session-ID") or get("x-session-id")
    except Exception:
        sid = None

    # 2) Django session cookie
    if not sid:
        try:
            hdr = None
            if headers:
                hdr = headers.get("cookie") or headers.get("Cookie")
            elif hasattr(req_or_ws, "headers"):
                hdr = req_or_ws.headers.get("cookie")  # type: ignore[attr-defined]
            if isinstance(hdr, str):
                for part in hdr.split(";"):
                    k, _, v = part.strip().partition("=")
                    if k.lower() in {"sessionid", "session_id"} and v:
                        sid = v.strip()
                        break
        except Exception:
            pass

    # 3) Fallback
    if not sid or not _SID_RX.match(str(sid)):
        sid = str(uuid.uuid4())

    return sid


def start(*args, **kwargs) -> Path:
    """
    Idempotently initialize per-session file and write a session_start event.

    Supports both modern and legacy call shapes:
    - start(session_id, persona, io_mode, *, bot=..., user_id=..., source=...)
    - start(bot, session_id, persona, io_mode, user_id=..., source=...)  # legacy
    """

    bot = kwargs.pop("bot", None) or kwargs.pop("bot_name", None)
    user_id = kwargs.pop("user_id", None)
    source = kwargs.pop("source", "ws")
    model = kwargs.pop("model", None)
    build_id = kwargs.pop("build_id", None)

    session_id = kwargs.pop("session_id", None)
    persona = kwargs.pop("persona", None)
    io_mode = kwargs.pop("io_mode", None)

    if session_id is None or persona is None or io_mode is None:
        if len(args) >= 4:
            bot = bot or args[0]
            session_id = args[1]
            persona = args[2]
            io_mode = args[3]
        elif len(args) >= 3:
            session_id = args[0]
            persona = args[1]
            io_mode = args[2]
        else:
            raise ValueError("start() requires session_id, persona, io_mode")

    bot_name = (bot or BOT_NAME or "thevoice").strip().lower() or "thevoice"
    if not _SID_RX.match(str(session_id)):
        session_id = str(uuid.uuid4())

    now = datetime.utcnow()
    key = (bot_name, session_id)
    fp = _SESSION_FILE.get(key)
    if not fp:
        fp = _date_dir(bot_name, now) / _file_name_for(now, session_id)
        _SESSION_FILE[key] = fp
    fp.parent.mkdir(parents=True, exist_ok=True)
    rec = {
        "ts": _utc_now_iso(),
        "type": "event",
        "bot": bot_name,
        "session_id": session_id,
        "persona": persona,
        "io_mode": io_mode,
        "source": source,
        "payload": {
            "name": "session_start",
            **({"model": model} if model else {}),
            **({"build_id": build_id} if build_id else {}),
            **({"django_user_id": user_id} if user_id else {}),
        },
    }
    _write_record(session_id, bot_name, rec)
    return fp


def _append_record(session_id: str, bot: str, record: Dict[str, Any]) -> None:
    fp = _resolve_or_discover_path(session_id, bot)
    record.setdefault("bot", bot)
    try:
        with fp.open("a", encoding="utf-8") as f:
            f.write(json.dumps(record, ensure_ascii=False) + "\n")
    except Exception:
        # best-effort – never raise into runtime
        pass
    # Best-effort mirror into Django with a shape it expects
    try:
        from server.crownland_site.telemetry.django_bridge import log_event_to_django  # type: ignore
        et = record.get("type")
        src = record.get("source") or "ws"
        persona = record.get("persona") or ""
        bot_name = record.get("bot") or BOT_NAME
        bridged: Dict[str, Any]
        if et == "user_prompt":
            prompt = None
            try:
                prompt = (record.get("payload") or {}).get("text")
            except Exception:
                pass
            bridged = {"type": "user_prompt", "prompt": prompt, "source": src}
        elif et == "bot_response":
            payload = record.get("payload") or {}
            # Try to map to a generic response
            content = None
            fmt = payload.get("format") if isinstance(payload, dict) else None
            if fmt == "text":
                content = payload.get("data")
            elif fmt == "sun_article":
                content = payload.get("data")
            bridged = {
                "type": "bot_response",
                "response": content if content is not None else payload,
                "content_type": "text",
                "source": src,
            }
        else:
            bridged = {"type": (record.get("payload") or {}).get("name") or et or "event", "source": src, **(record.get("payload") or {})}
        log_event_to_django(bot_name, session_id, bridged, persona=persona)
    except Exception:
        pass


def _submit_async(func: Callable[[], None]) -> None:
    global _EXECUTOR
    with _EXECUTOR_LOCK:
        if _EXECUTOR is None:
            _EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="session-log")
    future = _EXECUTOR.submit(func)
    with _PENDING_LOCK:
        _PENDING.add(future)

    def _cleanup(fut: Future) -> None:
        with _PENDING_LOCK:
            _PENDING.discard(fut)
        try:
            fut.result()
        except Exception:
            pass

    future.add_done_callback(_cleanup)


def _write_record(session_id: str, bot: str, record: Dict[str, Any]) -> None:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        _append_record(session_id, bot, record)
    else:
        _submit_async(lambda: _append_record(session_id, bot, record))


def flush_async_writes(timeout: Optional[float] = None) -> None:
    """Block until pending background writes are finished."""
    with _PENDING_LOCK:
        futures = list(_PENDING)
    for fut in futures:
        try:
            fut.result(timeout=timeout)
        except Exception:
            pass


def _normalize_bot(bot: Optional[str]) -> str:
    return (bot or BOT_NAME or "thevoice").strip().lower() or "thevoice"


def _meta_defaults(meta: Optional[dict]) -> dict:
    m = dict(meta or {})
    m.setdefault("persona", "")
    m.setdefault("io_mode", "")
    m.setdefault("source", "ws")
    m.setdefault("bot", BOT_NAME)
    return m


def _float_or_none(value: Any) -> Optional[float]:
    try:
        if value is None:
            return None
        return float(value)
    except (TypeError, ValueError):
        return None


def _ensure_asr_payload(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Derive latency/cost metadata if the caller did not supply it."""
    data = dict(payload)

    latency_ms = data.get("latency_ms")
    if latency_ms is None and isinstance(data.get("processing_ms"), (int, float)):
        try:
            data["latency_ms"] = int(float(data["processing_ms"]))
        except (TypeError, ValueError):
            pass

    duration = _float_or_none(data.get("duration_seconds"))
    if duration is None:
        chunks = data.get("chunks")
        if isinstance(chunks, int) and chunks > 0:
            duration = float(chunks * _WHISPER_CHUNK_SECONDS)
            data["duration_seconds"] = duration

    if data.get("cost_usd") is None and duration is not None:
        try:
            data["cost_usd"] = round((duration / 60.0) * _WHISPER_USD_PER_MINUTE, 6)
        except Exception:
            pass

    return data


def _annotate_latency_breakdown(payload: Dict[str, Any]) -> Dict[str, Any]:
    """
    Enrich latency breakdown events with totals, targets, and breach status.
    """
    data = dict(payload)
    stages = data.get("stages") or {}

    total_latency_ms: Optional[int] = None
    if isinstance(stages, dict):
        total = 0
        for value in stages.values():
            if isinstance(value, (int, float)):
                total += int(value)
        total_latency_ms = total if total > 0 else None

    targets = {
        "first_text_delta_ms": _LATENCY_FIRST_TOKEN_TARGET_MS,
        "total_latency_ms": _LATENCY_TOTAL_TARGET_MS,
    }

    breaches: list[str] = []
    first_delta = data.get("first_text_delta_ms")
    if isinstance(first_delta, (int, float)) and targets["first_text_delta_ms"]:
        if first_delta > targets["first_text_delta_ms"]:
            breaches.append("first_text_delta_ms")

    if total_latency_ms is not None and targets["total_latency_ms"]:
        if total_latency_ms > targets["total_latency_ms"]:
            breaches.append("total_latency_ms")

    data["total_latency_ms"] = total_latency_ms
    data["targets"] = targets
    data["latency_status"] = "breach" if breaches else "ok"
    if breaches:
        data["latency_breaches"] = breaches

    return data


def log_user_prompt(*args, **kwargs) -> None:
    """Flexible signature to keep BC.

    New: log_user_prompt(session_id, text, meta={...})
    Legacy: log_user_prompt(bot, session_id, text, source=..., user_id=...)
    """
    if len(args) >= 3:
        # legacy: (bot, session_id, text)
        bot_name = _normalize_bot(args[0])
        session_id = args[1]
        text = args[2]
        meta = {
            "source": kwargs.get("source") or "ws",
            "persona": kwargs.get("persona") or "",
            "io_mode": kwargs.get("io_mode") or "",
            "django_user_id": kwargs.get("user_id") or kwargs.get("django_user_id"),
        }
    else:
        # new: (session_id, text, meta?)
        session_id = args[0]
        text = args[1]
        meta = _meta_defaults(kwargs.get("meta"))
        bot_name = _normalize_bot(meta.get("bot") or kwargs.get("bot") or kwargs.get("bot_name"))

    rec = {
        "ts": _utc_now_iso(),
        "type": "user_prompt",
        "bot": bot_name,
        "session_id": session_id,
        "persona": meta.get("persona") or "",
        "io_mode": meta.get("io_mode") or "",
        "source": meta.get("source") or "ws",
        "payload": {"text": text},
    }
    _write_record(session_id, bot_name, rec)


def log_bot_response(*args, **kwargs) -> None:
    """Flexible signature to keep BC.

    New: log_bot_response(session_id, payload, meta={...})
    Legacy: log_bot_response(bot, session_id, payload, source=..., user_id=...)
    """
    intent = kwargs.pop("intent", None)
    if len(args) >= 3:
        # legacy
        bot_name = _normalize_bot(args[0])
        session_id = args[1]
        payload = args[2]
        meta = {
            "source": kwargs.get("source") or "ws",
            "persona": kwargs.get("persona") or "",
            "io_mode": kwargs.get("io_mode") or "",
            "django_user_id": kwargs.get("user_id") or kwargs.get("django_user_id"),
        }
    else:
        # new
        session_id = args[0]
        payload = args[1]
        meta = _meta_defaults(kwargs.get("meta"))
        bot_name = _normalize_bot(meta.get("bot") or kwargs.get("bot") or kwargs.get("bot_name"))

    rec = {
        "ts": _utc_now_iso(),
        "type": "bot_response",
        "bot": bot_name,
        "session_id": session_id,
        "persona": meta.get("persona") or "",
        "io_mode": meta.get("io_mode") or "",
        "source": meta.get("source") or "ws",
        "payload": payload,
    }
    if intent:
        rec["intent"] = intent
    _write_record(session_id, bot_name, rec)


def log_event(*args, **kwargs) -> None:
    """Flexible signature to keep BC.

    New: log_event(session_id, payload={...}, meta={...})
    Legacy: log_event(bot, session_id, payload)
    """
    if len(args) >= 3:
        session_id = args[1]
        payload = args[2]
        meta = {
            "persona": kwargs.get("persona") or "",
            "io_mode": kwargs.get("io_mode") or "",
            "source": kwargs.get("source") or (payload.get("source") if isinstance(payload, dict) else "ws"),
            "django_user_id": kwargs.get("user_id") or kwargs.get("django_user_id"),
        }
        bot_name = _normalize_bot(args[0])
    else:
        session_id = args[0]
        payload = args[1] if len(args) > 1 else (kwargs.get("payload") or {})
        meta = _meta_defaults(kwargs.get("meta"))
        bot_name = _normalize_bot(meta.get("bot") or kwargs.get("bot") or kwargs.get("bot_name"))

    if not isinstance(payload, dict):
        payload = {"value": payload}

    if payload.get("type") == "asr_result":
        payload = _ensure_asr_payload(payload)
    elif payload.get("type") == "latency_breakdown":
        payload = _annotate_latency_breakdown(payload)

    rec = {
        "ts": _utc_now_iso(),
        "type": "event",
        "bot": bot_name,
        "session_id": session_id,
        "persona": meta.get("persona") or "",
        "io_mode": meta.get("io_mode") or "",
        "source": meta.get("source") or "ws",
        "payload": payload,
    }
    _write_record(session_id, bot_name, rec)


def log_web_research_pending(
    bot: str,
    session_id: str,
    *,
    persona: Optional[str],
    reasons: Any,
    options: Any,
    question_preview: str,
    persona_notice: Optional[str] = None,
    status_label: Optional[str] = None,
    research_turn: Optional[int] = None,
    tool_call_id: Optional[str] = None,
    source: Optional[str] = None,
    io_mode: Optional[str] = None,
) -> None:
    """
    Convenience wrapper to record a web search start event.
    """
    payload = {
        "type": "web_research_pending",
        "persona": persona,
        "question_preview": question_preview,
        "reasons": reasons,
        "options": options,
    }
    if persona_notice:
        payload["notice"] = persona_notice
    if status_label:
        payload["status_label"] = status_label
    if research_turn is not None:
        payload["research_turn"] = research_turn
    if tool_call_id:
        payload["tool_call_id"] = tool_call_id
    log_event(
        bot,
        session_id,
        payload,
        persona=persona,
        source=source,
        io_mode=io_mode,
    )


def log_web_research_released(
    bot: str,
    session_id: str,
    *,
    persona: Optional[str],
    duration_ms: Optional[int],
    success: bool,
    response_preview: str,
    reasons: Any,
    options: Any,
    persona_notice: Optional[str] = None,
    status_label: Optional[str] = None,
    research_turn: Optional[int] = None,
    tool_call_id: Optional[str] = None,
    result_age_ms: Optional[int] = None,
    source: Optional[str] = None,
    io_mode: Optional[str] = None,
) -> None:
    payload = {
        "type": "web_research_released",
        "persona": persona,
        "duration_ms": duration_ms,
        "success": bool(success),
        "response_preview": response_preview,
        "reasons": reasons,
        "options": options,
    }
    age_ms = result_age_ms if result_age_ms is not None else duration_ms
    if persona_notice:
        payload["notice"] = persona_notice
    if status_label:
        payload["status_label"] = status_label
    if research_turn is not None:
        payload["research_turn"] = research_turn
    if tool_call_id:
        payload["tool_call_id"] = tool_call_id
    if age_ms is not None:
        payload["result_age_ms"] = age_ms
    log_event(
        bot,
        session_id,
        payload,
        persona=persona,
        source=source,
        io_mode=io_mode,
    )
