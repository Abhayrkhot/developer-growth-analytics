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
            f"production build served by `next start` (commit `{data['git_sha']}`), analytics "
            "enabled against a stub ingestion endpoint. Articles are measured at both experiment "
            "arms; treatment pages load their demo, catalog included, during the page load. "
            "Scores are "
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
        "batched": "Micro-batching, one batch in flight, 2 ms wait",
        "pipelined": "Pipelined micro-batching, one batch per vCPU, no wait",
    }
    head = [
        f"| Strategy (same code, same {env['api_vcpus']} vCPU) | Sessions at p95 < {slo} ms "
        "and < 1% errors | p99 there | Next step up |",
        "|---|---:|---:|---|",
    ]
    for mode, m in data["modes"].items():
        cap = m["capacity_sessions"]
        at = next((s for s in m["steps"] if s["sessions"] == cap), None)
        above = next((s for s in m["steps"] if s["sessions"] > cap), None)
        over = (
            f"{above['sessions']:,}: p95 {above['p95_ms']:.0f} ms, {above['error_rate']:.1%} errors"
            if above
            else "not reached"
        )
        p99 = f"{at['p99_ms']:.0f} ms" if at else "n/a"
        head.append(f"| {names[mode]} | {cap:,} | {p99} | {over} |")
    best = data.get("best_mode")
    steps = data["modes"][best]["steps"] if best else []
    batches = any(s.get("server", {}).get("embed_mean_batch", 1.0) != 1.0 for s in steps)
    rows = [
        "| Sessions | Runs/s | p50 | p95 | p99 | Errors | Shed | Cache hits |"
        + (" Mean embed batch |" if batches else ""),
        "|---:|---:|---:|---:|---:|---:|---:|---:|" + ("---:|" if batches else ""),
    ]
    for s in steps:
        rows.append(
            f"| {s['sessions']:,} | {s['runs_per_s']:.1f} | {s['p50_ms']:.0f} ms | "
            f"{s['p95_ms']:.0f} ms | {s['p99_ms']:.0f} ms | {s['error_rate']:.2%} | {s['shed']} | "
            f"{s['cache_hit_rate']:.0%} |"
            + (f" {s.get('server', {}).get('embed_mean_batch', 0):.1f} |" if batches else "")
        )
    return "\n".join(
        [
            *head,
            "",
            f"{names[best] if best else 'Best strategy'} (the service default), step by step:",
            "",
            *rows,
            "",
            f"k6 session model: each session runs a demo, then thinks 3 to 10 s, 40% router, 40% "
            f"retrieval, 20% quantize, 30% example inputs. Latency is of successful runs, in the "
            f"steady state after a {env['ramp_s']} s ramp, over {env['hold_s']} s per step; "
            f"errors include every rejected run. API pinned to CPUs {env['api_cpus']} (one "
            f"hyperthreaded P-core of a {env['host_cpu']}), k6 and Postgres on other cores; "
            f"every run is written to Postgres. Commit `{env['git_sha']}`. Source: "
            f"[`results/loadtest/{data['label']}/summary.json`]"
            f"(results/loadtest/{data['label']}/summary.json).",
        ]
    )


def experiments() -> str:
    sim = _load("experiments/validation.json")
    rct = _load("experiments/hillstrom.json")
    if sim is None or rct is None:
        return "_Not measured yet._"
    aa, ab, ab2 = sim["aa"], sim["ab"], sim["ab_larger_n"]
    n = sim["planned_n_per_arm_for_24_to_30_pct"]

    def pct(x: float) -> str:
        return f"{x:.1%}"

    sim_rows = [
        "| Procedure | False positives (A/A) | Power at "
        f"{n:,}/arm | Power at {2 * n:,}/arm | Mean stop, {2 * n:,}/arm max |",
        "|---|---:|---:|---:|---:|",
        f"| Fixed horizon, one look | {pct(aa['reject_rate']['fixed_horizon_one_look'])} | "
        f"{pct(ab['reject_rate']['fixed_horizon_one_look'])} | "
        f"{pct(ab2['reject_rate']['fixed_horizon_one_look'])} | {2 * n:,} (no early stop) |",
        f"| z test at every look (peeking) | "
        f"{pct(aa['reject_rate']['peeking_z_test_every_look'])} | "
        f"{pct(ab['reject_rate']['peeking_z_test_every_look'])} | "
        f"{pct(ab2['reject_rate']['peeking_z_test_every_look'])} | "
        f"{ab2['mean_units_per_arm_at_stop']['peeking_z_test_every_look']:,.0f} |",
        f"| Mixture SPRT at every look (used) | {pct(aa['reject_rate']['msprt_every_look'])} | "
        f"{pct(ab['reject_rate']['msprt_every_look'])} | "
        f"{pct(ab2['reject_rate']['msprt_every_look'])} | "
        f"{ab2['mean_units_per_arm_at_stop']['msprt_every_look']:,.0f} |",
    ]
    ra = sim["regression_adjustment"]
    srm = sim["srm_detection"]
    fh, adj, rep, pl = (
        rct["fixed_horizon"],
        rct["regression_adjusted"],
        rct["sequential_replay"],
        rct["placebo_aa_on_no_email_arm"],
    )
    return "\n".join(
        [
            "**Simulated** (known truth; tests the statistics, not the site): 24% baseline, "
            f"24% to 30% for the A/B rows, {aa['sims']:,} experiments per row, "
            f"{aa['looks']} looks.",
            "",
            *sim_rows,
            "",
            "Peeking's power is not comparable: it buys it with a "
            f"{pct(aa['reject_rate']['peeking_z_test_every_look'])} false-positive rate. "
            f"Interval coverage: fixed-horizon {pct(ab['coverage']['fixed_interval_at_end'])}; "
            "the confidence sequence held at every look simultaneously in "
            f"{pct(ab['coverage']['confidence_sequence_all_looks'])} of runs. SRM at p < 0.001 "
            f"with {srm['n_total']:,} units: a 52/48 split is caught "
            f"{pct(srm['share_0.52'])} of the time, 55/45 {pct(srm['share_0.55'])}. Regression "
            f"adjustment on first-touch channel cut variance by only "
            f"{pct(ra['variance_reduction'])} (coverage {pct(ra['adjusted']['coverage'])}): new "
            "visitors have no pre-period behaviour to adjust for.",
            "",
            f"**Real randomized trial**: {rct['dataset']}, {rct['rows']:,} customers. Men's "
            f"e-mail vs no e-mail, site visits: {pct(fh['control_mean'])} to "
            f"{pct(fh['treatment_mean'])}, +{fh['diff'] * 100:.2f} points "
            f"[{fh['ci'][0] * 100:.2f}, {fh['ci'][1] * 100:.2f}]; SRM p = "
            f"{rct['srm']['p_value']:.2f}. Regression adjustment: variance "
            f"-{pct(adj['variance_reduction'])}. Replayed in {rep['orders']} random arrival "
            f"orders, the sequential test stopped in {pct(rep['stopped_share'])} of them at a "
            f"median {rep['median_units_per_arm_at_stop']:,.0f} per arm (of "
            f"{rep['units_per_arm_available']:,}), and its confidence sequence at the stop "
            "contained the full-sample estimate "
            f"{pct(rep['cs_at_stop_contains_full_sample_estimate'])} of the time. Placebo A/A on "
            f"the real no-e-mail arm ({pl['sims']:,} splits): "
            f"{pct(pl['fixed_horizon_false_positive_rate'])} false positives at one look, "
            f"{pct(pl['msprt_false_positive_rate_checking_every_look'])} for the sequential test "
            "checked every 250 units.",
            "",
            "Sources: [`results/experiments/validation.json`]"
            "(results/experiments/validation.json), "
            "[`results/experiments/hillstrom.json`](results/experiments/hillstrom.json).",
        ]
    )


SECTIONS: dict[str, Callable[[], str]] = {
    "experiments": experiments,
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
