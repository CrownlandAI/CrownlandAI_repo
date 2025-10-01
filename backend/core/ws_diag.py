# backend/core/ws_diag.py
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from fastapi import WebSocket


def _now_iso() -> str:
    """UTC-Zeitstempel im ISO-Format."""
    return datetime.now(timezone.utc).isoformat()


async def _safe_send(ws: WebSocket, payload: Mapping[str, Any]) -> None:
    """
    Sendet JSON sicher über den WebSocket. Schluckt Sendefehler, damit
    Diagnostik nie den Hauptfluss unterbricht.
    """
    try:
        await ws.send_text(json.dumps(payload))
    except Exception as e:
        # Kein harter Fehler im Diag-Pfad; best effort Log.
        try:
            print(f"[WS-DIAG] send failed: {e}")
        except Exception:
            pass


async def send_ws_diagnostic(
    ws: WebSocket,
    stage: str,
    msg: str,
    *,
    level: str = "info",
    sid: Optional[str] = None,
    extra: Optional[Mapping[str, Any]] = None,
) -> None:
    """
    Standard-Diagnostikframe.
    - stage: Pfad/Komponente (z. B. 'tts', 'server', 'asr')
    - level: 'info' | 'warning' | 'error'
    - sid:   optionale Session-ID
    - extra: optionales JSON-Objekt mit Zusatzdaten
    """
    payload: dict[str, Any] = {
        "type": "diagnostic",
        "ts": _now_iso(),
        "stage": stage,
        "level": level,
        "msg": msg,
    }
    if sid:
        payload["sid"] = sid
    if extra is not None:
        try:
            json.dumps(extra)  # Validierung auf JSON-Fähigkeit
            payload["extra"] = extra
        except Exception:
            payload["extra"] = str(extra)

    await _safe_send(ws, payload)


# Bequeme Shortcuts für unterschiedliche Schweregrade --------------------------

async def send_ws_info(
    ws: WebSocket, stage: str, msg: str, *, sid: Optional[str] = None, extra: Optional[Mapping[str, Any]] = None
) -> None:
    await send_ws_diagnostic(ws, stage, msg, level="info", sid=sid, extra=extra)


async def send_ws_warning(
    ws: WebSocket, stage: str, msg: str, *, sid: Optional[str] = None, extra: Optional[Mapping[str, Any]] = None
) -> None:
    await send_ws_diagnostic(ws, stage, msg, level="warning", sid=sid, extra=extra)


async def send_ws_error(
    ws: WebSocket, stage: str, msg: str, *, sid: Optional[str] = None, extra: Optional[Mapping[str, Any]] = None
) -> None:
    await send_ws_diagnostic(ws, stage, msg, level="error", sid=sid, extra=extra)


# Ergänzende, optionale Frames --------------------------------------------------

async def send_ws_metric(
    ws: WebSocket,
    name: str,
    value: float,
    *,
    unit: Optional[str] = None,
    tags: Optional[Mapping[str, Any]] = None,
    sid: Optional[str] = None,
) -> None:
    """
    Lightweight-Metrik an den Client (z. B. Dauer, Längen, Zähler).
    Client kann das loggen/anzeigen – kein Prometheus-Ersatz.
    """
    payload: dict[str, Any] = {
        "type": "metric",
        "ts": _now_iso(),
        "name": name,
        "value": value,
    }
    if unit:
        payload["unit"] = unit
    if tags is not None:
        try:
            json.dumps(tags)
            payload["tags"] = tags
        except Exception:
            payload["tags"] = str(tags)
    if sid:
        payload["sid"] = sid

    await _safe_send(ws, payload)


async def send_ws_progress(
    ws: WebSocket,
    label: str,
    current: int,
    total: int,
    *,
    sid: Optional[str] = None,
    extra: Optional[Mapping[str, Any]] = None,
) -> None:
    """
    Fortschritts-Frame (0..total). 'ratio' wird für die UI mitgeliefert.
    """
    ratio = (float(current) / float(total)) if total else None
    payload: dict[str, Any] = {
        "type": "progress",
        "ts": _now_iso(),
        "label": label,
        "current": int(current),
        "total": int(total),
        "ratio": ratio,
    }
    if sid:
        payload["sid"] = sid
    if extra is not None:
        try:
            json.dumps(extra)
            payload["extra"] = extra
        except Exception:
            payload["extra"] = str(extra)

    await _safe_send(ws, payload)
