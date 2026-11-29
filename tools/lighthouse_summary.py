"""Summarize a Lighthouse CI run into results/lighthouse/<label>.json.

    uv run python tools/lighthouse_summary.py apps/web/.lighthouseci/reports \
        --label box-mobile --out results/lighthouse/box-mobile.json

Scores are the median over runs per URL (the same aggregation the CI budgets use). Timing
metrics and page weight come from Lighthouse's representative (median) run for each URL.
"""

from __future__ import annotations

import argparse
import json
import statistics
import subprocess
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

CATEGORIES = ("performance", "accessibility", "best-practices", "seo")
METRICS = {
    "first-contentful-paint": "fcp_ms",
    "largest-contentful-paint": "lcp_ms",
    "total-blocking-time": "tbt_ms",
    "cumulative-layout-shift": "cls",
    "speed-index": "speed_index_ms",
    "interactive": "tti_ms",
}


# Paths the built site depends on. The run is labelled dirty only if one of these differs from
# the commit, so unrelated work in progress (for example in services/) does not taint it.
SITE_PATHS = [
    "apps/web",
    "packages/events",
    "package.json",
    "pnpm-lock.yaml",
    "pnpm-workspace.yaml",
]


def _git_sha(root: Path) -> str:
    def git(*args: str) -> str:
        out = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True)
        return out.stdout.strip()

    try:
        sha = git("rev-parse", "--short=7", "HEAD") or "unknown"
        top = git("rev-parse", "--show-toplevel")
        dirty = git("-C", top, "status", "--porcelain", "--", *SITE_PATHS) if top else ""
    except OSError:
        return "unknown"
    return f"{sha}-dirty" if dirty else sha


def _bytes(report: dict[str, Any], resource_type: str) -> int:
    items = report["audits"]["resource-summary"]["details"]["items"]
    for item in items:
        if item["resourceType"] == resource_type:
            return int(item["transferSize"])
    return 0


def summarize(reports_dir: Path, label: str) -> dict[str, Any]:
    manifest = json.loads((reports_dir / "manifest.json").read_text())
    by_url: dict[str, list[dict[str, Any]]] = {}
    for entry in manifest:
        by_url.setdefault(entry["url"], []).append(entry)

    pages: list[dict[str, Any]] = []
    env: dict[str, Any] = {}
    for url, runs in sorted(by_url.items()):
        rep_entry = next((r for r in runs if r.get("isRepresentativeRun")), runs[0])
        report = json.loads(Path(rep_entry["jsonPath"]).read_text())
        if not env:
            cfg = report["configSettings"]
            env = {
                "lighthouse": report["lighthouseVersion"],
                "user_agent": report["environment"]["hostUserAgent"],
                "form_factor": cfg["formFactor"],
                "throttling_method": cfg["throttlingMethod"],
                "throttling": cfg["throttling"],
                "benchmark_index": report["environment"].get("benchmarkIndex"),
            }
        scores = {
            cat: round(100 * statistics.median(r["summary"][cat] for r in runs))
            for cat in CATEGORIES
        }
        metrics = {
            key: round(report["audits"][audit]["numericValue"], 3 if key == "cls" else 0)
            for audit, key in METRICS.items()
        }
        pages.append(
            {
                "path": urlparse(url).path,
                "runs": len(runs),
                "scores_median": scores,
                "scores_min": {
                    cat: round(100 * min(r["summary"][cat] for r in runs)) for cat in CATEGORIES
                },
                "representative_run": metrics,
                "transfer_bytes": {
                    "total": _bytes(report, "total"),
                    "script": _bytes(report, "script"),
                    "stylesheet": _bytes(report, "stylesheet"),
                    "document": _bytes(report, "document"),
                },
            }
        )
    return {
        "label": label,
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "git_sha": _git_sha(reports_dir),
        "environment": env,
        "pages": pages,
        "worst_median": {cat: min(p["scores_median"][cat] for p in pages) for cat in CATEGORIES},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("reports", type=Path, help="LHCI filesystem upload directory")
    ap.add_argument("--label", required=True)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args(argv)
    summary = summarize(args.reports, args.label)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(summary, indent=2) + "\n")
    worst = summary["worst_median"]
    print(f"{len(summary['pages'])} pages, worst median scores: {worst}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
