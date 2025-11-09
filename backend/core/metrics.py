from __future__ import annotations

import logging
from typing import Any, Dict, Optional

log = logging.getLogger("crownland.metrics")

try:
    from prometheus_client import Counter, Gauge, Histogram  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    Counter = None  # type: ignore[assignment]
    Gauge = None  # type: ignore[assignment]
    Histogram = None  # type: ignore[assignment]


class _NoOpMetric:
    """Fallback metric that ignores all operations when prometheus_client is absent."""

    def labels(self, *args: Any, **kwargs: Any) -> "_NoOpMetric":  # noqa: D401
        return self

    def observe(self, _value: float) -> None:
        return None

    def inc(self, _value: float = 1.0) -> None:
        return None

    def set(self, _value: float) -> None:
        return None


def _build_histogram(name: str, documentation: str, label_names: tuple[str, ...], buckets: Optional[tuple[float, ...]] = None):
    if Histogram is None:
        return _NoOpMetric()
    if buckets:
        return Histogram(name, documentation, labelnames=label_names, buckets=buckets)
    return Histogram(name, documentation, labelnames=label_names)


def _build_counter(name: str, documentation: str, label_names: tuple[str, ...]):
    if Counter is None:
        return _NoOpMetric()
    return Counter(name, documentation, labelnames=label_names)


def _build_gauge(name: str, documentation: str, label_names: tuple[str, ...]):
    if Gauge is None:
        return _NoOpMetric()
    return Gauge(name, documentation, labelnames=label_names)


_ASR_LATENCY = _build_histogram(
    "crownland_asr_latency_seconds",
    "Wall-clock latency for ASR requests (including preprocessing).",
    ("backend", "model"),
    buckets=(0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, 16.0, float("inf")),
)
_ASR_API_LATENCY = _build_histogram(
    "crownland_asr_api_latency_seconds",
    "Latency spent waiting on upstream ASR providers.",
    ("backend", "model"),
    buckets=(0.1, 0.25, 0.5, 1.0, 2.0, 4.0, 8.0, float("inf")),
)
_ASR_AUDIO_SECONDS = _build_counter(
    "crownland_asr_audio_seconds_total",
    "Total audio duration processed by ASR backends.",
    ("backend", "model"),
)
_ASR_COST_USD = _build_counter(
    "crownland_asr_cost_usd_total",
    "Cumulative ASR spend in USD.",
    ("backend", "model"),
)
_ASR_RETRIES = _build_counter(
    "crownland_asr_retry_total",
    "Number of retry attempts performed by ASR backends.",
    ("backend", "model"),
)
_ASR_ERRORS = _build_counter(
    "crownland_asr_errors_total",
    "Count of failed ASR attempts by backend.",
    ("backend", "model", "reason"),
)

_RAG_LATENCY = _build_gauge(
    "crownland_rag_latency_seconds",
    "Elapsed wall-clock time spent performing retrieval (RAG).",
    ("source", "persona"),
)

_TTS_FALLBACK = _build_counter(
    "crownland_tts_fallback_total",
    "Count of turns where prerecorded TTS fallback audio was used.",
    ("source", "persona"),
)


def _labels(backend: Optional[str], model: Optional[str]) -> Dict[str, str]:
    return {
        "backend": (backend or "unknown").strip() or "unknown",
        "model": (model or "unknown").strip() or "unknown",
    }


def observe_asr_success(
    *,
    backend: Optional[str],
    model: Optional[str],
    latency_ms: Optional[int],
    api_latency_ms: Optional[int],
    duration_seconds: Optional[float],
    cost_usd: Optional[float],
    retries: Optional[int] = None,
) -> None:
    """
    Record metrics for a successful transcription run.
    """

    labels = _labels(backend, model)
    if latency_ms is not None:
        _ASR_LATENCY.labels(**labels).observe(max(0.0, latency_ms / 1000.0))
    if api_latency_ms is not None:
        _ASR_API_LATENCY.labels(**labels).observe(max(0.0, api_latency_ms / 1000.0))
    if duration_seconds:
        _ASR_AUDIO_SECONDS.labels(**labels).inc(max(0.0, float(duration_seconds)))
    if cost_usd:
        _ASR_COST_USD.labels(**labels).inc(max(0.0, float(cost_usd)))
    if retries:
        _ASR_RETRIES.labels(**labels).inc(max(0, int(retries)))


def observe_asr_failure(*, backend: Optional[str], model: Optional[str], reason: str) -> None:
    """
    Record metrics for a failed transcription attempt.
    """

    labels = _labels(backend, model)
    reason_label = (reason or "unknown").strip() or "unknown"
    _ASR_ERRORS.labels(labels["backend"], labels["model"], reason_label).inc()


def record_rag_latency(
    *,
    source: Optional[str],
    persona: Optional[str],
    latency_ms: Optional[int],
    chunk_count: Optional[int] = None,
) -> None:
    """
    Record the latest retrieval latency for a persona/source pair.
    """

    if latency_ms is None:
        return
    _ = chunk_count  # reserved for future histogram aggregation
    label_source = (source or "unknown").strip() or "unknown"
    label_persona = (persona or "unknown").strip() or "unknown"
    # Convert ms to seconds for Prometheus gauge
    _RAG_LATENCY.labels(label_source, label_persona).set(max(0.0, float(latency_ms) / 1000.0))


def increment_tts_fallback(*, source: Optional[str], persona: Optional[str]) -> None:
    """Increment fallback counter when prerecorded audio replaces realtime TTS."""
    label_source = (source or "unknown").strip() or "unknown"
    label_persona = (persona or "unknown").strip() or "unknown"
    _TTS_FALLBACK.labels(label_source, label_persona).inc()
