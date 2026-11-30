"""Monte Carlo validation of the experiment engine, into results/experiments/validation.json.

    uv run python -m dga_analytics.validate --out results/experiments/validation.json

SIMULATED DATA: these runs test the statistics, not the site. Every simulation knows the true
effect, so error rates, power and interval coverage can be measured directly:

1. A/A: no true effect. How often does each procedure declare a winner?
   one look at the planned sample size, z test at every look ("peeking"), and the mixture SPRT
   checked at every look.
2. A/B: a true effect. Power and the average sample size at which each procedure stops.
3. Coverage of the fixed-horizon interval (at the end) and of the confidence sequence (at every
   look simultaneously).
4. SRM: how often a sample ratio mismatch of a given size is caught at p < 0.001.
5. Regression adjustment: bias and interval width with and without pre-exposure covariates.
"""

from __future__ import annotations

import argparse
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import numpy as np
from scipy import stats as sps

from dga_analytics.stats import regression_adjusted, sample_size_per_arm, srm_test

ALPHA = 0.05


def _looks(n: int, every: int) -> np.ndarray[Any, Any]:
    return np.arange(every, n + 1, every)


def sequential_paths(
    rng: np.random.Generator, sims: int, n: int, p_c: float, p_t: float, every: int, tau2: float
) -> dict[str, Any]:
    """Simulate `sims` experiments; evaluate every procedure at looks of `every` units per arm."""
    y_c = rng.random((sims, n)) < p_c
    y_t = rng.random((sims, n)) < p_t
    looks = _looks(n, every)
    s_c = np.cumsum(y_c, axis=1)[:, looks - 1].astype(np.float64)
    s_t = np.cumsum(y_t, axis=1)[:, looks - 1].astype(np.float64)
    m_c, m_t = s_c / looks, s_t / looks
    # Bernoulli variance with the small-sample correction, floored to stay positive.
    v_c = np.maximum(m_c * (1 - m_c), 1e-9) * looks / (looks - 1)
    v_t = np.maximum(m_t * (1 - m_t), 1e-9) * looks / (looks - 1)
    var = (v_c + v_t) / looks
    diff = m_t - m_c
    z = np.abs(diff) / np.sqrt(var)
    p_fixed = 2 * sps.norm.sf(z)
    log_lambda = 0.5 * np.log(var / (var + tau2)) + tau2 * diff**2 / (2 * var * (var + tau2))
    p_seq = np.minimum.accumulate(np.minimum(1.0, np.exp(-log_lambda)), axis=1)
    half = np.sqrt(var * (var + tau2) / tau2 * (np.log((var + tau2) / var) - 2 * np.log(ALPHA)))
    lo = np.maximum.accumulate(diff - half, axis=1)
    hi = np.minimum.accumulate(diff + half, axis=1)
    true = p_t - p_c
    z_a = sps.norm.ppf(1 - ALPHA / 2)
    end_lo = diff[:, -1] - z_a * np.sqrt(var[:, -1])
    end_hi = diff[:, -1] + z_a * np.sqrt(var[:, -1])

    def first_stop(reject: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
        any_ = reject.any(axis=1)
        idx = np.where(any_, reject.argmax(axis=1), len(looks) - 1)
        return looks[idx]

    peek_reject = p_fixed < ALPHA
    seq_reject = p_seq < ALPHA
    return {
        "sims": sims,
        "n_per_arm": n,
        "look_every": every,
        "looks": len(looks),
        "p_control": p_c,
        "p_treatment": p_t,
        "tau": float(np.sqrt(tau2)),
        "reject_rate": {
            "fixed_horizon_one_look": float((p_fixed[:, -1] < ALPHA).mean()),
            "peeking_z_test_every_look": float(peek_reject.any(axis=1).mean()),
            "msprt_every_look": float(seq_reject.any(axis=1).mean()),
        },
        "mean_units_per_arm_at_stop": {
            "peeking_z_test_every_look": float(first_stop(peek_reject).mean()),
            "msprt_every_look": float(first_stop(seq_reject).mean()),
        },
        "coverage": {
            "fixed_interval_at_end": float(((end_lo <= true) & (true <= end_hi)).mean()),
            "confidence_sequence_all_looks": float(
                ((lo <= true) & (true <= hi)).all(axis=1).mean()
            ),
        },
    }


def srm_detection(rng: np.random.Generator, sims: int, n_total: int, share: float) -> float:
    treat = rng.binomial(n_total, share, size=sims)
    hits = sum(srm_test((int(n_total - t), int(t)), (0.5, 0.5)).mismatch for t in treat)
    return hits / sims


def regression_adjustment(rng: np.random.Generator, sims: int, n: int) -> dict[str, Any]:
    """Activation that depends on channel (as on a real site); true lift +6 points everywhere."""
    base = np.array([0.15, 0.20, 0.35, 0.30, 0.25])  # direct, search, hn, reddit, email
    share = np.array([0.30, 0.25, 0.20, 0.15, 0.10])
    effect = 0.06
    raw_est, adj_est, raw_se, adj_se, adj_cover = [], [], [], [], []
    for _ in range(sims):
        ch = rng.choice(len(base), size=2 * n, p=share)
        treated = rng.random(2 * n) < 0.5
        y = (rng.random(2 * n) < base[ch] + effect * treated).astype(np.float64)
        x = np.eye(len(base))[ch][:, 1:]  # one-hot, first channel as reference
        res = regression_adjusted(y, treated, x)
        adj_est.append(res.diff)
        adj_se.append(res.se)
        raw_se.append(res.unadjusted_se)
        raw_est.append(float(y[treated].mean() - y[~treated].mean()))
        adj_cover.append(res.ci[0] <= effect <= res.ci[1])
    return {
        "sims": sims,
        "n_per_arm": n,
        "true_effect": effect,
        "unadjusted": {"mean_estimate": float(np.mean(raw_est)), "mean_se": float(np.mean(raw_se))},
        "adjusted": {
            "mean_estimate": float(np.mean(adj_est)),
            "mean_se": float(np.mean(adj_se)),
            "coverage": float(np.mean(adj_cover)),
        },
        "variance_reduction": float(1 - (np.mean(adj_se) / np.mean(raw_se)) ** 2),
    }


def run(seed: int = 0, sims: int = 4000) -> dict[str, Any]:
    rng = np.random.default_rng(seed)
    base, target = 0.24, 0.30
    n = sample_size_per_arm(base, target)  # planned sample size for a 6-point lift
    tau2 = (target - base) ** 2
    every = max(25, n // 40)  # about 40 looks: a daily check over a slow-traffic run
    return {
        "label": "SIMULATED: validation of the statistics, not data about the site",
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "seed": seed,
        "alpha": ALPHA,
        "planned_n_per_arm_for_24_to_30_pct": n,
        "aa": sequential_paths(rng, sims, n, base, base, every, tau2),
        "ab": sequential_paths(rng, sims, n, base, target, every, tau2),
        "ab_larger_n": sequential_paths(rng, sims, 2 * n, base, target, every, tau2),
        "srm_detection": {
            f"share_{s}": srm_detection(rng, 2000, 2 * n, s) for s in (0.5, 0.52, 0.55)
        }
        | {"n_total": 2 * n, "threshold_p": 0.001},
        "regression_adjustment": regression_adjustment(rng, 500, 2000),
    }


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--seed", type=int, default=0)
    ap.add_argument("--sims", type=int, default=4000)
    args = ap.parse_args()
    result = run(args.seed, args.sims)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps({k: result[k] for k in ("aa", "ab", "srm_detection")}, indent=1)[:3000])


if __name__ == "__main__":
    main()
