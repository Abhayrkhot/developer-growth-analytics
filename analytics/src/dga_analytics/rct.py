"""Check the experiment engine on a real randomized trial: Hillstrom's MineThatData e-mail test.

    uv run python -m dga_analytics.rct data/rct/hillstrom.csv \
        --out results/experiments/hillstrom.json

64,000 customers were randomly assigned to a men's e-mail, a women's e-mail or no e-mail
(Kevin Hillstrom, MineThatData E-Mail Analytics and Data Mining Challenge, 2008). The engine is
run on "Mens E-Mail" vs "No E-Mail" with site visit as the metric:

* SRM across the three arms (they were assigned in equal thirds);
* the fixed-horizon estimate, and the regression-adjusted one using pre-treatment covariates
  (recency, purchase history, product lines, zip code type, new customer, channel);
* the sequential test replayed over random arrival orders: when would it have stopped, and did
  its confidence sequence contain the full-sample estimate;
* placebo A/A: random halves of the real no-e-mail arm, to measure false positives on a real
  outcome distribution instead of a simulated one.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

import numpy as np

from dga_analytics.stats import SequentialTest, difference, regression_adjusted, srm_test

ARMS = ("Mens E-Mail", "Womens E-Mail", "No E-Mail")


def load(path: Path) -> dict[str, np.ndarray[Any, Any]]:
    with path.open(newline="") as f:
        rows = list(csv.DictReader(f))
    zips = sorted({r["zip_code"] for r in rows})
    channels = sorted({r["channel"] for r in rows})
    x = np.array(
        [
            [
                float(r["recency"]),
                np.log1p(float(r["history"])),
                float(r["mens"]),
                float(r["womens"]),
                float(r["newbie"]),
                *(float(r["zip_code"] == z) for z in zips[1:]),
                *(float(r["channel"] == c) for c in channels[1:]),
            ]
            for r in rows
        ]
    )
    return {
        "segment": np.array([r["segment"] for r in rows]),
        "visit": np.array([float(r["visit"]) for r in rows]),
        "conversion": np.array([float(r["conversion"]) for r in rows]),
        "x": x,
    }


def sequential_replays(
    y_c: np.ndarray[Any, Any],
    y_t: np.ndarray[Any, Any],
    full_diff: float,
    tau2: float,
    every: int,
    orders: int,
    rng: np.random.Generator,
) -> dict[str, Any]:
    stops, covered, stopped = [], 0, 0
    n = min(len(y_c), len(y_t))
    for _ in range(orders):
        a, b = rng.permutation(y_c)[:n], rng.permutation(y_t)[:n]
        test = SequentialTest(tau2)
        stop_at = None
        for k in range(every, n + 1, every):
            look = test.update(a[:k].sum(), a[:k].sum(), k, b[:k].sum(), b[:k].sum(), k)
            if stop_at is None and test.rejected:
                stop_at = k
                covered += look.cs[0] <= full_diff <= look.cs[1]
        if stop_at is not None:
            stopped += 1
            stops.append(stop_at)
    return {
        "orders": orders,
        "look_every_per_arm": every,
        "stopped_share": stopped / orders,
        "median_units_per_arm_at_stop": float(np.median(stops)) if stops else None,
        "p90_units_per_arm_at_stop": float(np.percentile(stops, 90)) if stops else None,
        "units_per_arm_available": n,
        "cs_at_stop_contains_full_sample_estimate": covered / max(stopped, 1),
    }


def placebo(
    y: np.ndarray[Any, Any], tau2: float, every: int, sims: int, rng: np.random.Generator
) -> dict[str, Any]:
    fixed = seq = 0
    half = len(y) // 2
    for _ in range(sims):
        perm = rng.permutation(y)
        a, b = perm[:half], perm[half : 2 * half]
        fixed += difference(a, b).p_value < 0.05
        test = SequentialTest(tau2)
        for k in range(every, half + 1, every):
            test.update(a[:k].sum(), a[:k].sum(), k, b[:k].sum(), b[:k].sum(), k)
            if test.rejected:
                seq += 1
                break
    return {
        "sims": sims,
        "units_per_arm": half,
        "fixed_horizon_false_positive_rate": fixed / sims,
        "msprt_false_positive_rate_checking_every_look": seq / sims,
    }


def analyze(path: Path, seed: int = 0) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    d = load(path)
    seg, y, x = d["segment"], d["visit"], d["x"]
    counts = tuple(int((seg == a).sum()) for a in ARMS)
    srm = srm_test(counts, (1 / 3, 1 / 3, 1 / 3))
    mask = (seg == "Mens E-Mail") | (seg == "No E-Mail")
    treated = seg[mask] == "Mens E-Mail"
    y2, x2 = y[mask], x[mask]
    fixed = difference(y2[~treated], y2[treated])
    adjusted = regression_adjusted(y2, treated, x2)
    tau2 = 0.02**2  # tuned for a 2-point lift: a plausible prior effect size for an e-mail
    return {
        "dataset": "Hillstrom MineThatData E-Mail Analytics Challenge (2008)",
        "source_sha256": hashlib.sha256(path.read_bytes()).hexdigest(),
        "rows": len(y),
        "arms": dict(zip(ARMS, counts, strict=True)),
        "srm": {"chi2": srm.chi2, "p_value": srm.p_value, "mismatch": srm.mismatch},
        "comparison": "Mens E-Mail vs No E-Mail, metric: visit",
        "fixed_horizon": asdict(fixed),
        "regression_adjusted": {
            "diff": adjusted.diff,
            "se": adjusted.se,
            "ci": adjusted.ci,
            "variance_reduction": adjusted.variance_reduction,
            "covariates": "recency, log1p(history), mens, womens, newbie, zip_code, channel",
        },
        "sequential_replay": sequential_replays(
            y[seg == "No E-Mail"], y[seg == "Mens E-Mail"], fixed.diff, tau2, 250, 200, rng
        ),
        "placebo_aa_on_no_email_arm": placebo(y[seg == "No E-Mail"], tau2, 250, 1000, rng),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("csv", type=Path)
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    result = analyze(args.csv)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result, indent=1))


if __name__ == "__main__":
    main()
