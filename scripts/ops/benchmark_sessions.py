"""
Aggregate latency and cost benchmarks from session JSONL logs.

Example:
  python scripts/ops/benchmark_sessions.py --bot thevoice --root var/sessions --since 2025-11-01 --json

The script scans `var/sessions/<bot>/` (or a custom root), extracts `latency_breakdown`
events plus ASR cost/latency entries, and prints percentile summaries per model/persona.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, date
from pathlib import Path
from statistics import mean
from typing import Iterable, Optional


@dataclass
class TurnMetrics:
    model: str
    persona: str
    first_text_ms: Optional[float]
    total_ms: Optional[float]
    stages: dict[str, float]
    text_only: bool
    ts: Optional[datetime]


@dataclass
class AsrMetrics:
    latency_ms: Optional[float]
    cost_usd: Optional[float]
    backend: str
    model: Optional[str]
    ts: Optional[datetime]


def parse_ts(raw: str | None) -> Optional[datetime]:
    if not raw:
        return None
    try:
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except Exception:
        return None


def quantile(values: list[float], q: float) -> Optional[float]:
    if not values:
        return None
    values = sorted(values)
    if len(values) == 1:
        return values[0]
    idx = (len(values) - 1) * q
    lower = int(idx)
    upper = min(lower + 1, len(values) - 1)
    if lower == upper:
        return values[lower]
    fraction = idx - lower
    return values[lower] + (values[upper] - values[lower]) * fraction


def summarize(values: list[float]) -> dict[str, Optional[float]]:
    if not values:
        return {"count": 0, "p50": None, "p95": None, "min": None, "max": None}
    return {
        "count": len(values),
        "p50": quantile(values, 0.5),
        "p95": quantile(values, 0.95),
        "min": min(values),
        "max": max(values),
    }


def should_include(ts: Optional[datetime], since: Optional[date], until: Optional[date]) -> bool:
    if not ts:
        return True
    if since and ts.date() < since:
        return False
    if until and ts.date() > until:
        return False
    return True


def iter_session_files(root: Path, bot: str) -> Iterable[Path]:
    base = root / bot
    if not base.exists():
        return []
    return sorted(base.rglob("*.jsonl"))


def load_records(path: Path) -> Iterable[dict]:
    with path.open("r", encoding="utf-8") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError:
                continue


def extract_metrics(
    root: Path,
    bot: str,
    since: Optional[date],
    until: Optional[date],
    persona_filter: set[str] | None,
) -> tuple[list[TurnMetrics], list[AsrMetrics]]:
    turns: list[TurnMetrics] = []
    asrs: list[AsrMetrics] = []

    for file_path in iter_session_files(root, bot):
        current_model = "unknown"
        for rec in load_records(file_path):
            ts = parse_ts(rec.get("ts") or rec.get("timestamp"))
            if not should_include(ts, since, until):
                continue

            persona = (rec.get("persona") or "").strip() or "unknown"
            if persona_filter and persona not in persona_filter:
                continue

            if rec.get("type") == "event":
                payload = rec.get("payload") or {}
                ptype = payload.get("type")
                if ptype == "llm_call":
                    current_model = payload.get("model") or current_model
                elif ptype == "latency_breakdown":
                    stages = {
                        k: float(v)
                        for k, v in (payload.get("stages") or {}).items()
                        if isinstance(v, (int, float))
                    }
                    total_ms = payload.get("total_latency_ms")
                    if total_ms is None and stages:
                        total_ms = sum(stages.values())
                    first = payload.get("first_text_delta_ms")
                    turns.append(
                        TurnMetrics(
                            model=current_model,
                            persona=persona,
                            first_text_ms=float(first) if isinstance(first, (int, float)) else None,
                            total_ms=float(total_ms) if isinstance(total_ms, (int, float)) else None,
                            stages=stages,
                            text_only=bool(payload.get("text_only")),
                            ts=ts,
                        )
                    )
                elif ptype == "asr_result":
                    latency = payload.get("latency_ms") or payload.get("processing_ms")
                    asrs.append(
                        AsrMetrics(
                            latency_ms=float(latency) if isinstance(latency, (int, float)) else None,
                            cost_usd=float(payload.get("cost_usd"))
                            if isinstance(payload.get("cost_usd"), (int, float))
                            else None,
                            backend=str(payload.get("backend") or ""),
                            model=payload.get("backend_model"),
                            ts=ts,
                        )
                    )
    return turns, asrs


def render_summary(turns: list[TurnMetrics], asrs: list[AsrMetrics]) -> dict:
    by_model: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    for turn in turns:
        if turn.first_text_ms is not None:
            by_model[turn.model]["first"].append(turn.first_text_ms)
        if turn.total_ms is not None:
            by_model[turn.model]["total"].append(turn.total_ms)

    asr_latencies = [a.latency_ms for a in asrs if a.latency_ms is not None]
    asr_costs = [a.cost_usd for a in asrs if a.cost_usd is not None]

    return {
        "turns_total": len(turns),
        "models": {
            model: {
                "first_text_ms": summarize(vals.get("first", [])),
                "total_ms": summarize(vals.get("total", [])),
            }
            for model, vals in by_model.items()
        },
        "asr": {
            "count": len(asrs),
            "latency_ms": summarize(asr_latencies),
            "cost_usd": {
                "total": sum(asr_costs) if asr_costs else 0.0,
                "mean": mean(asr_costs) if asr_costs else None,
            },
        },
    }


def print_human(summary: dict) -> None:
    print(f"Turns analyzed: {summary['turns_total']}")
    if not summary.get("models"):
        print("No latency_breakdown events found.")
        return
    print("\nPer model:")
    for model, stats in summary["models"].items():
        first = stats["first_text_ms"]
        total = stats["total_ms"]
        print(f"- {model}: {total['count']} turns")
        print(
            f"    first_text_ms p50={first['p50']:.0f} p95={first['p95']:.0f} "
            f"min={first['min']:.0f} max={first['max']:.0f}"
            if first["count"]
            else "    first_text_ms: n/a"
        )
        print(
            f"    total_ms      p50={total['p50']:.0f} p95={total['p95']:.0f} "
            f"min={total['min']:.0f} max={total['max']:.0f}"
            if total["count"]
            else "    total_ms: n/a"
        )
    asr = summary["asr"]
    if asr["count"]:
        lat = asr["latency_ms"]
        print("\nASR:")
        print(
            f"  latency_ms p50={lat['p50']:.0f} p95={lat['p95']:.0f} "
            f"min={lat['min']:.0f} max={lat['max']:.0f}"
            if lat["count"]
            else "  latency_ms: n/a"
        )
        cost = asr["cost_usd"]
        print(f"  cost_usd: total={cost['total']:.4f} mean={cost['mean']:.4f}" if cost["mean"] is not None else f"  cost_usd: total={cost['total']:.4f}")


def main() -> None:
    parser = argparse.ArgumentParser(description="Benchmark latency/cost from session logs.")
    parser.add_argument("--root", type=Path, default=Path("var/sessions"), help="Root directory containing bot session logs.")
    parser.add_argument("--bot", default="thevoice", help="Bot slug (subfolder under root).")
    parser.add_argument("--since", type=str, help="Only include records on/after this date (YYYY-MM-DD).")
    parser.add_argument("--until", type=str, help="Only include records on/before this date (YYYY-MM-DD).")
    parser.add_argument("--persona", action="append", help="Optional persona filter (can be set multiple times).")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Emit JSON summary instead of text.")
    args = parser.parse_args()

    since = datetime.fromisoformat(args.since).date() if args.since else None
    until = datetime.fromisoformat(args.until).date() if args.until else None
    persona_filter = set(args.persona) if args.persona else None

    turns, asrs = extract_metrics(args.root, args.bot, since, until, persona_filter)
    summary = render_summary(turns, asrs)

    if args.as_json:
        print(json.dumps(summary, indent=2))
    else:
        print_human(summary)


if __name__ == "__main__":
    main()
