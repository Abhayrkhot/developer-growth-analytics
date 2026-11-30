"""Summarize a capacity sweep (loadtest/run_capacity.sh) into results/loadtest/<label>/summary.json.

    uv run python tools/loadtest_summary.py results/loadtest/box-2vcpu

Capacity for a mode is the largest step whose steady-state p95 latency (of successful runs) is
under the SLO and whose error rate (any non-200, including shed and rate-limited runs) is
under 1%.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any

MODES = ("inline", "threadpool", "batched", "pipelined")
MAX_ERROR_RATE = 0.01


def _step(path: Path) -> dict[str, Any]:
    d = json.loads(path.read_text())
    # Latency of successful runs: shed requests return in milliseconds and would flatter p95.
    lat = d.get("ok_latency_ms") or d["run_latency_ms"] or {}
    runs = int((d.get("runs") or {}).get("count", 0))
    hold = d["params"]["hold_s"]
    err = float((d.get("run_errors") or {}).get("rate", 1.0))
    step = {
        "sessions": d["params"]["sessions"],
        "runs": runs,
        "runs_per_s": round(runs / hold, 2) if hold else None,
        "p50_ms": round(lat.get("med", 0.0), 1),
        "p95_ms": round(lat.get("p(95)", 0.0), 1),
        "p99_ms": round(lat.get("p(99)", 0.0), 1),
        "max_ms": round(lat.get("max", 0.0), 1),
        "error_rate": round(err, 5),
        "shed": int((d.get("shed") or {}).get("count", 0)),
        "rate_limited": int((d.get("rate_limited") or {}).get("count", 0)),
        "cache_hit_rate": round(float((d.get("cache_hit") or {}).get("rate", 0.0)), 4),
        "per_demo_p95_ms": {
            demo: round(v["p(95)"], 1) for demo, v in (d.get("per_demo") or {}).items() if v
        },
    }
    step["meets_slo"] = step["p95_ms"] < d["params"]["slo_ms"] and err < MAX_ERROR_RATE
    metrics = path.with_suffix(".metrics.txt")
    if metrics.exists():
        step["server"] = _server_metrics(metrics.read_text())
    return step


def _server_metrics(text: str) -> dict[str, Any]:
    """Mean embedding batch size over the whole run, from the service's Prometheus counters."""
    out: dict[str, Any] = {}
    for batcher in ("embed", "route", "search"):
        s = re.search(rf'dga_batch_size_sum{{batcher="{batcher}"}} ([0-9.e+]+)', text)
        c = re.search(rf'dga_batch_size_count{{batcher="{batcher}"}} ([0-9.e+]+)', text)
        if s and c and float(c.group(1)) > 0:
            out[f"{batcher}_mean_batch"] = round(float(s.group(1)) / float(c.group(1)), 2)
    return out


def summarize(directory: Path) -> dict[str, Any]:
    env = json.loads((directory / "env.json").read_text())
    slo = None
    modes: dict[str, Any] = {}
    for mode in MODES:
        files = sorted(directory.glob(f"{mode}-*.json"), key=lambda p: int(p.stem.split("-")[1]))
        if not files:
            continue
        steps = [_step(f) for f in files]
        slo = slo or json.loads(files[0].read_text())["params"]["slo_ms"]
        passing = [s["sessions"] for s in steps if s["meets_slo"]]
        # Capacity is the largest passing step below the first failing one.
        capacity = 0
        for s in steps:
            if not s["meets_slo"]:
                break
            capacity = s["sessions"]
        modes[mode] = {"capacity_sessions": capacity, "passing": passing, "steps": steps}
    return {
        "label": directory.name,
        "slo_p95_ms": slo,
        "max_error_rate": MAX_ERROR_RATE,
        "env": env,
        "modes": modes,
        "best_mode": best_mode(modes),
    }


def best_mode(modes: dict[str, Any]) -> str | None:
    """The strategy with the most sessions within the SLO; ties go to the lower p99 there."""

    def p99_at_capacity(m: dict[str, Any]) -> float:
        at = [s for s in m["steps"] if s["sessions"] == m["capacity_sessions"]]
        return at[0]["p99_ms"] if at else float("inf")

    ranked = sorted(
        modes, key=lambda k: (-modes[k]["capacity_sessions"], p99_at_capacity(modes[k]))
    )
    return ranked[0] if ranked and modes[ranked[0]]["capacity_sessions"] > 0 else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("directory", type=Path)
    args = ap.parse_args()
    summary = summarize(args.directory)
    (args.directory / "summary.json").write_text(json.dumps(summary, indent=2) + "\n")
    for mode, m in summary["modes"].items():
        print(
            f"{mode}: capacity {m['capacity_sessions']} sessions; "
            + ", ".join(
                f"{s['sessions']}:{s['p95_ms']:.0f}ms/{s['error_rate']:.1%}" for s in m["steps"]
            )
        )
    print(f"best: {summary['best_mode']}")


if __name__ == "__main__":
    main()
