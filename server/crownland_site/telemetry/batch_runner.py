"""Utility helpers to execute persona batch runs for Django admin and CLI.

The management command and admin view both rely on this module to:

* validate persona selections and input questions
* enforce a process-wide lock to avoid concurrent batch executions
* stream questions over the websocket dialog endpoint and persist results
* update the `BatchTestRun` model with status, counts and telemetry metadata

The run is intentionally synchronous from the caller's point of view, but we
use an asyncio event loop under the hood because the websocket client is
async‑first.  Callers should wrap invocations in a thread if they need the UI
to stay responsive.
"""

from __future__ import annotations

import asyncio
import json
import os
import threading
import uuid
from contextlib import asynccontextmanager, contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Iterator, Sequence

import httpx
from django.db import transaction
from django.utils import timezone as dj_timezone

from backend.core.paths import BATCH_RESULTS_ROOT
from scripts import log_session

from .models import BatchTestRun


DEFAULT_API_BASE = "http://127.0.0.1:8002/api/thevoice"
RESULT_ROOT = BATCH_RESULTS_ROOT / "thevoice"
LOCK_PATH = RESULT_ROOT / "run_batch.lock"

PERSONA_CHOICES = ("altman", "anand", "young", "sun")


class BatchRunError(RuntimeError):
    """Raised when the batch run fails before completion."""


_CANCEL_LOCK = threading.Lock()
_CANCEL_FLAGS: dict[int, threading.Event] = {}


class BatchRunCancelled(BatchRunError):
    """Raised when a batch execution was cancelled by the operator."""

    def __init__(self, message: str = "Batch run cancelled.", *, summaries: Sequence["PersonaRunSummary"] | None = None):
        super().__init__(message)
        self.summaries = list(summaries or [])


def _register_cancel_event(run_id: int) -> threading.Event:
    with _CANCEL_LOCK:
        event = _CANCEL_FLAGS.get(run_id)
        if event is None:
            event = threading.Event()
            _CANCEL_FLAGS[run_id] = event
        return event


def clear_cancel_request(run_id: int) -> None:
    """Remove any stored cancellation flag for a finished run."""
    with _CANCEL_LOCK:
        _CANCEL_FLAGS.pop(run_id, None)


def request_cancel(run_id: int) -> bool:
    """
    Signal cancellation for the given run.

    Returns True when this call triggered the cancellation (i.e. the flag
    was not set yet), False if a cancellation request was already pending.
    """
    with _CANCEL_LOCK:
        event = _CANCEL_FLAGS.get(run_id)
        if event is None:
            event = threading.Event()
            _CANCEL_FLAGS[run_id] = event
        already = event.is_set()
        event.set()
        return not already


def is_cancel_requested(run_id: int) -> bool:
    with _CANCEL_LOCK:
        event = _CANCEL_FLAGS.get(run_id)
        return bool(event and event.is_set())


def normalise_personas(values: Iterable[str]) -> list[str]:
    """Return canonical persona slugs in a stable order."""

    seen = []
    allowed = {p: p for p in PERSONA_CHOICES}
    for raw in values:
        if not raw:
            continue
        key = str(raw).strip().lower()
        alias = allowed.get(key)
        if alias and alias not in seen:
            seen.append(alias)
    return seen or list(PERSONA_CHOICES)


def split_questions(source: str) -> list[str]:
    """Split user-supplied questions into distinct prompts."""

    prompts: list[str] = []
    for line in source.splitlines():
        text = line.strip()
        if text:
            prompts.append(text)
    return prompts


def load_questions(source_file: str, inline_blob: str, default: str = "test_questions.txt") -> tuple[list[str], str, str]:
    """Resolve questions from either inline text or a file path."""

    inline = inline_blob or ""
    if inline.strip():
        return split_questions(inline), "", inline

    path = source_file.strip() if source_file else default
    candidate = Path(path)
    if not candidate.is_absolute():
        candidate = (ROOT / path).resolve()

    if not candidate.exists():
        raise BatchRunError(f"Questions file not found: {candidate}")

    try:
        data = candidate.read_text(encoding="utf-8")
    except OSError as exc:
        raise BatchRunError(f"Failed to read question file {candidate}: {exc}") from exc

    return split_questions(data), str(candidate), ""


def _bool_from_header(value: str | None) -> bool:
    if value is None:
        return False
    return str(value).strip().lower() in {"1", "true", "yes", "on", "y"}


@contextmanager
def _acquire_lock() -> Iterator[None]:
    RESULT_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(str(LOCK_PATH), os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
        os.write(fd, str(os.getpid()).encode("ascii", "ignore"))
        os.close(fd)
    except FileExistsError as exc:
        raise BatchRunError("Another batch run is already in progress.") from exc

    try:
        yield
    finally:
        try:
            os.remove(LOCK_PATH)
        except FileNotFoundError:
            pass


@dataclass
class PersonaTurnResult:
    persona: str
    question: str
    response_text: str | None
    response_payload: dict | None
    diagnostics: list[dict]


@dataclass
class PersonaRunSummary:
    persona: str
    session_id: str
    turns: list[PersonaTurnResult]


async def _run_persona(
    client: httpx.AsyncClient,
    *,
    ws_url: str,
    persona: str,
    questions: Sequence[str],
    text_only: bool,
    result_file,
    cancel_event: threading.Event | None = None,
) -> PersonaRunSummary:
    """Execute all prompts for a single persona over one websocket session."""

    import websockets

    headers = {}
    if text_only:
        headers["X-Text-Only"] = "1"

    def _cancelled() -> bool:
        return bool(cancel_event and cancel_event.is_set())

    if _cancelled():
        raise BatchRunCancelled()

    try:
        async with websockets.connect(ws_url, extra_headers=headers) as ws:
            ready_raw = await ws.recv()
            if isinstance(ready_raw, bytes):
                raise BatchRunError("Unexpected binary handshake from dialog endpoint")
            try:
                ready_msg = json.loads(ready_raw)
            except Exception as exc:  # pragma: no cover - defensive
                raise BatchRunError("Could not parse handshake JSON") from exc

            session_id = ready_msg.get("sid") or str(uuid.uuid4())

            persona_headers = {"X-Session-ID": session_id}
            if text_only:
                persona_headers["X-Text-Only"] = "1"

            ack = await client.post(
                "/persona",
                json={"persona": persona},
                headers=persona_headers,
                timeout=httpx.Timeout(10.0, connect=3.0),
            )
            ack.raise_for_status()

            turns: list[PersonaTurnResult] = []

            for idx, question in enumerate(questions, start=1):
                if _cancelled():
                    raise BatchRunCancelled()
                await ws.send(question)

                diagnostics: list[dict] = []
                response_payload: dict | None = None
                response_text: str | None = None

                while True:
                    if _cancelled():
                        raise BatchRunCancelled()
                    try:
                        message = await asyncio.wait_for(ws.recv(), timeout=1.0)
                    except asyncio.TimeoutError:
                        if _cancelled():
                            raise BatchRunCancelled()
                        continue
                    if isinstance(message, bytes):
                        diagnostics.append({"type": "audio", "bytes": len(message)})
                        continue

                    try:
                        payload = json.loads(message)
                    except json.JSONDecodeError:
                        diagnostics.append({"type": "raw", "value": message})
                        continue

                    msg_type = str(payload.get("type") or payload.get("format") or "").lower()
                    diagnostics.append(payload)

                    if msg_type in {"diagnostic", "interrupt"}:
                        continue

                    if msg_type in {"sun_article", "response_text", "bot_response"}:
                        response_payload = payload
                        if msg_type == "response_text":
                            response_text = payload.get("text")
                        elif msg_type == "sun_article":
                            response_text = payload.get("headline")
                        elif msg_type == "bot_response":
                            data = payload.get("data") or {}
                            if isinstance(data, dict):
                                response_text = data.get("text") or data.get("body")
                        break

                    fmt = str(payload.get("format") or "").lower()
                    if fmt in {"text", "sun_article"}:
                        response_payload = payload
                        data = payload.get("data") or {}
                        if fmt == "text" and isinstance(data, dict):
                            response_text = data.get("text")
                        elif fmt == "sun_article" and isinstance(data, dict):
                            response_text = data.get("headline") or data.get("dek")
                        break

                ts = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
                result_file.write(
                    f"[{ts}] persona={persona} #{idx}\nQ: {question}\n"
                )
                if response_text:
                    result_file.write(f"A: {response_text}\n")
                else:
                    result_file.write("A: (see payload)\n")
                result_file.write("---\n")
                result_file.flush()

                turns.append(
                    PersonaTurnResult(
                        persona=persona,
                        question=question,
                        response_text=response_text,
                        response_payload=response_payload,
                        diagnostics=diagnostics,
                    )
                )

            return PersonaRunSummary(persona=persona, session_id=session_id, turns=turns)
    except BatchRunError:
        raise
    except httpx.HTTPError as exc:
        raise BatchRunError(f"Persona {persona}: HTTP error {exc}") from exc
    except Exception as exc:  # pragma: no cover - defensive umbrella
        raise BatchRunError(f"Persona {persona}: websocket failure {exc}") from exc


async def _execute_async(
    *,
    personas: Sequence[str],
    questions: Sequence[str],
    text_only: bool,
    result_file,
    api_base: str,
    cancel_event: threading.Event | None = None,
) -> list[PersonaRunSummary]:
    if not questions:
        raise BatchRunError("No questions to execute.")

    ws_url = api_base.replace("http://", "ws://").replace("https://", "wss://")
    if not ws_url.endswith("/ws/dialog"):
        ws_url = ws_url.rstrip("/") + "/ws/dialog"

    async with httpx.AsyncClient(base_url=api_base.rstrip("/")) as client:
        summaries: list[PersonaRunSummary] = []
        for persona in personas:
            if cancel_event and cancel_event.is_set():
                raise BatchRunCancelled(summaries=summaries)
            try:
                summary = await _run_persona(
                    client,
                    ws_url=ws_url,
                    persona=persona,
                    questions=questions,
                    text_only=text_only,
                    result_file=result_file,
                    cancel_event=cancel_event,
                )
            except BatchRunCancelled as exc:
                raise BatchRunCancelled(summaries=summaries) from exc
            summaries.append(summary)
        return summaries


def execute_batch(
    *,
    personas: Sequence[str],
    questions: Sequence[str],
    text_only: bool,
    source_file: str = "",
    inline_blob: str = "",
    run: BatchTestRun | None = None,
    triggered_by_id: int | None = None,
    api_base: str = DEFAULT_API_BASE,
) -> list[PersonaRunSummary]:
    """Public entry point used by both admin UI and CLI command."""

    persona_list = normalise_personas(personas)
    question_list = list(questions)

    timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    RESULT_ROOT.mkdir(parents=True, exist_ok=True)
    result_file_path = RESULT_ROOT / f"batch_results_{timestamp}.txt"

    cancel_event: threading.Event | None = None

    with _acquire_lock():
        started_at = dj_timezone.now()
        if run is not None:
            cancel_event = _register_cancel_event(run.id)
            with transaction.atomic():
                run.status = BatchTestRun.STATUS_RUNNING
                run.started_at = started_at
                run.triggered_by_id = triggered_by_id
                run.personas = persona_list
                run.text_only = bool(text_only)
                run.question_count = len(persona_list) * len(question_list)
                run.source_file = source_file
                run.inline_questions = inline_blob
                run.result_file = str(result_file_path)
                run.save(update_fields=[
                    "status",
                    "started_at",
                    "triggered_by",
                    "personas",
                    "text_only",
                    "question_count",
                    "source_file",
                    "inline_questions",
                    "result_file",
                ])
        else:
            cancel_event = threading.Event()

        summaries: list[PersonaRunSummary] = []

        try:
            with result_file_path.open("w", encoding="utf-8") as fp:
                fp.write("# Crownland AI – Batch Test Results\n")
                fp.write(f"# Started: {started_at.isoformat()}\n")
                fp.write(f"# Personas: {', '.join(persona_list)}\n")
                fp.write(f"# Text-Only: {text_only}\n")
                fp.write("\n")

                summaries = asyncio.run(
                    _execute_async(
                        personas=persona_list,
                        questions=question_list,
                        text_only=text_only,
                        result_file=fp,
                        api_base=api_base,
                        cancel_event=cancel_event,
                    )
                )

        except BatchRunCancelled as exc:
            summaries = list(exc.summaries)
            finished_at = dj_timezone.now()
            last_session_id = summaries[-1].session_id if summaries else ""
            session_path = log_session.find_existing_session_path(last_session_id) if last_session_id else None
            if run is not None:
                with transaction.atomic():
                    run.status = BatchTestRun.STATUS_ABORTED
                    run.finished_at = finished_at
                    run.duration_seconds = (finished_at - started_at).total_seconds()
                    run.result_file = str(result_file_path)
                    run.session_log_path = str(session_path) if session_path else ""
                    run.last_session_id = last_session_id
                    run.error_message = "Cancelled by operator"
                    run.save(update_fields=[
                        "status",
                        "finished_at",
                        "duration_seconds",
                        "result_file",
                        "session_log_path",
                        "last_session_id",
                        "error_message",
                    ])
            return summaries
        except Exception as exc:
            finished_at = dj_timezone.now()
            if run is not None:
                with transaction.atomic():
                    run.status = BatchTestRun.STATUS_FAILED
                    run.finished_at = finished_at
                    run.duration_seconds = (finished_at - started_at).total_seconds()
                    run.error_message = str(exc)
                    run.save(update_fields=[
                        "status",
                        "finished_at",
                        "duration_seconds",
                        "error_message",
                    ])
            raise
        else:
            finished_at = dj_timezone.now()
            last_session_id = summaries[-1].session_id if summaries else ""
            session_path = log_session.find_existing_session_path(last_session_id) if last_session_id else None

            if run is not None:
                with transaction.atomic():
                    run.status = BatchTestRun.STATUS_SUCCESS
                    run.finished_at = finished_at
                    run.duration_seconds = (finished_at - started_at).total_seconds()
                    run.result_file = str(result_file_path)
                    run.session_log_path = str(session_path) if session_path else ""
                    run.last_session_id = last_session_id
                    run.error_message = ""
                    run.save(update_fields=[
                        "status",
                        "finished_at",
                        "duration_seconds",
                        "result_file",
                        "session_log_path",
                        "last_session_id",
                        "error_message",
                    ])
            return summaries
        finally:
            if run is not None:
                clear_cancel_request(run.id)
