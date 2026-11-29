"""Render the README's result sections from files in results/.

    uv run python tools/gen_readme.py          # rewrite README.md in place
    uv run python tools/gen_readme.py --check  # exit 1 if README.md is out of date

Each section lives between `<!-- BEGIN:name -->` and `<!-- END:name -->` markers. A section whose
results file does not exist yet renders as a short "not measured yet" line, never a number.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
RESULTS = ROOT / "results"


def _load(rel: str) -> dict[str, Any] | None:
    path = RESULTS / rel
    return json.loads(path.read_text()) if path.exists() else None


def _kb(n: int) -> str:
    return f"{n / 1024:.0f} KB"


def lighthouse() -> str:
    data = _load("lighthouse/box-mobile.json")
    if data is None:
        return "_Not measured yet._"
    env = data["environment"]
    t = env["throttling"]
    runs = {p["runs"] for p in data["pages"]}
    rows = [
        "| Page | Performance | Accessibility | Best practices | SEO | LCP | TBT | CLS | JS |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p in data["pages"]:
        s, m = p["scores_median"], p["representative_run"]
        rows.append(
            f"| `{p['path']}` | {s['performance']} | {s['accessibility']} | "
            f"{s['best-practices']} | {s['seo']} | {m['lcp_ms'] / 1000:.2f} s | "
            f"{m['tbt_ms']:.0f} ms | {m['cls']:.3f} | {_kb(p['transfer_bytes']['script'])} |"
        )
    worst = data["worst_median"]
    lowest = min(worst.values())
    return "\n".join(
        [
            f"Lowest median score on any page and category: **{lowest}**. Worst page per "
            f"category: performance {worst['performance']}, accessibility "
            f"{worst['accessibility']}, best practices {worst['best-practices']}, "
            f"SEO {worst['seo']}.",
            "",
            *rows,
            "",
            f"Lighthouse {env['lighthouse']}, {env['form_factor']} preset, "
            f"{env['throttling_method']} throttling ({t['rttMs']:.0f} ms RTT, "
            f"{t['throughputKbps'] / 1024:.1f} Mbps, {t['cpuSlowdownMultiplier']:g}x CPU "
            f"slowdown), median of {', '.join(str(r) for r in sorted(runs))} runs per page, "
            f"production build served by `next start` (commit `{data['git_sha']}`). Scores are "
            f"medians; LCP, TBT, CLS and JS (transferred script bytes) are from the median run. "
            f"Source: [`results/lighthouse/box-mobile.json`](results/lighthouse/box-mobile.json).",
        ]
    )


def retrieval_quality() -> str:
    data = _load("retrieval/demo_quality.json")
    if data is None:
        return "_Not measured yet._"
    rows = [
        "| Pipeline | Recall@10 [95% CI] | Both gold paragraphs in top 10 |",
        "|---|---:|---:|",
    ]
    for name, m in data["pipelines"].items():
        lo, hi = m["recall@10_ci95"]
        rows.append(
            f"| {name} | {m['recall@10']:.1%} [{lo:.1%}, {hi:.1%}] | {m['both_hops@10']:.1%} |"
        )
    lat = data["latency_ms_per_query_batched"]
    cfg = data["config"]
    return "\n".join(
        [
            *rows,
            "",
            f"{data['questions']} answerable questions from the {data['suite']}. "
            f"{cfg['embedder']}; HNSW M={cfg['dense_index']['M']}, efSearch="
            f"{cfg['dense_index']['efSearch']} (top-10 overlap with exact search "
            f"{data['hnsw_vs_exact_top10_overlap']:.1%}); BM25 k1={cfg['bm25']['k1']}, "
            f"b={cfg['bm25']['b']}; weighted fusion alpha={cfg['fusion']['alpha']} over the top "
            f"{cfg['fusion']['depth']} of each; no reranker. Per query, batched: embedding "
            f"{lat['embed']:.1f} ms, HNSW {lat['hnsw']:.2f} ms, BM25 {lat['bm25']:.2f} ms. "
            "Source: [`results/retrieval/demo_quality.json`](results/retrieval/demo_quality.json).",
        ]
    )


def loadtest() -> str:
    data = _load("loadtest/box-2vcpu/summary.json")
    if data is None:
        return "_Not measured yet._"
    env = data["env"]
    slo = data["slo_p95_ms"]
    names = {
        "inline": "Inference on the event loop",
        "threadpool": "Thread pool, one request per call",
        "batched": "Micro-batching + admission control",
    }
    head = [
        f"| Strategy (same code, same {len(env['api_cpus'].split(','))} vCPU) | Sessions at "
        f"p95 < {slo} ms and < 1% errors |",
        "|---|---:|",
    ]
    for mode, m in data["modes"].items():
        head.append(f"| {names[mode]} | {m['capacity_sessions']:,} |")
    rows = [
        "| Sessions | Runs/s | p50 | p95 | p99 | Errors | Shed | Cache hits | Mean embed batch |",
        "|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    best = data["modes"].get("batched", {"steps": []})
    for s in best["steps"]:
        rows.append(
            f"| {s['sessions']:,} | {s['runs_per_s']:.1f} | {s['p50_ms']:.0f} ms | "
            f"{s['p95_ms']:.0f} ms | {s['p99_ms']:.0f} ms | {s['error_rate']:.2%} | {s['shed']} | "
            f"{s['cache_hit_rate']:.0%} | {s.get('server', {}).get('embed_mean_batch', 0):.1f} |"
        )
    return "\n".join(
        [
            *head,
            "",
            "Micro-batching + admission control, step by step:",
            "",
            *rows,
            "",
            f"k6 session model: each session runs a demo, then thinks 3 to 10 s, 40% router, 40% "
            f"retrieval, 20% quantize, 30% example inputs. Latency is the steady state after a "
            f"{env['ramp_s']} s ramp, over {env['hold_s']} s per step. API pinned to CPUs "
            f"{env['api_cpus']} (one hyperthreaded P-core of an {env['host_cpu']}), k6 and "
            f"Postgres on other cores; every run is written to Postgres. Commit "
            f"`{env['git_sha']}`. Source: "
            f"[`results/loadtest/{data['label']}/summary.json`]"
            f"(results/loadtest/{data['label']}/summary.json).",
        ]
    )


SECTIONS: dict[str, Callable[[], str]] = {
    "lighthouse": lighthouse,
    "retrieval": retrieval_quality,
    "loadtest": loadtest,
}


def render(text: str) -> str:
    for name, fn in SECTIONS.items():
        pattern = re.compile(rf"(<!-- BEGIN:{name} -->\n).*?(<!-- END:{name} -->)", re.S)
        match = pattern.search(text)
        if match is None:
            raise SystemExit(f"README.md has no {name} section markers")
        text = text[: match.end(1)] + fn().rstrip("\n") + "\n" + text[match.start(2) :]
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    current = README.read_text()
    rendered = render(current)
    if args.check:
        if rendered != current:
            print("README.md is out of date: run tools/gen_readme.py", file=sys.stderr)
            return 1
        return 0
    README.write_text(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
