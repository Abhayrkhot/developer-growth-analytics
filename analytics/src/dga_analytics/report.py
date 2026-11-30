"""Analyse an experiment from the warehouse, as pre-registered in docs/experiments/<key>.md.

    dga-analytics report --experiment onboarding_v1 --dsn postgres://... --out report.json

Units come from analytics.fct_experiment_units (dbt), and only units whose outcome window has
closed are used. Each unit's arm is recomputed from its visitor id (intention to treat); units
whose logged exposure disagrees are counted. The decision applies the pre-registered rule to the
always-valid (mixture SPRT) result, replayed over daily looks in exposure order.
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import numpy as np
import psycopg
from dga_events import EXPERIMENTS
from dga_events.assignment import assign
from dga_events.generated import EXPERIMENT_CONFIG

from dga_analytics.stats import SequentialTest, difference, regression_adjusted, srm_test

PLAN = {
    "onboarding_v1": {
        "tau": 0.06,
        "alpha": 0.05,
        "max_units_per_arm": 1718,
        "max_days": 56,
        "window_hours": 24,
        "guardrail_failure_rate_points": 0.02,
        "guardrail_lcp_p75_ms": 2500.0,
        "max_assignment_mismatch": 0.005,
    }
}

UNITS = """
select distinct_id, variant, first_exposed_at, coalesce(channel, 'unknown'),
       coalesce(landing_slug, ''), returning_visitor, outcome_activated
from analytics.fct_experiment_units
where experiment = %s and first_exposed_at < %s
order by first_exposed_at
"""
RUNS_AFTER = """
select r.distinct_id, r.status
from analytics.fct_experiment_units as u
join analytics.stg_demo_runs as r
  on r.distinct_id = u.distinct_id
 and r.created_at >= u.first_exposed_at
 and r.created_at < u.first_exposed_at + make_interval(hours => %s)
where u.experiment = %s and u.first_exposed_at < %s
"""
LCP_AFTER = """
select e.distinct_id, e.vital_value
from analytics.fct_experiment_units as u
join analytics.stg_events as e
  on e.distinct_id = u.distinct_id and e.ts >= u.first_exposed_at
where u.experiment = %s and u.first_exposed_at < %s
  and e.event = 'web_vital_reported' and e.vital_metric = 'LCP'
"""


def _one_hot(values: list[str]) -> np.ndarray[Any, Any]:
    levels = sorted(set(values))[1:]  # first level is the reference
    return np.array([[float(v == lv) for lv in levels] for v in values]).reshape(len(values), -1)


def analyze(
    conn: psycopg.Connection[Any], experiment: str, now: datetime | None = None
) -> dict[str, Any]:
    plan = PLAN[experiment]
    now = now or datetime.now(UTC)
    closed_before = now - timedelta(hours=plan["window_hours"])
    rows = conn.execute(UNITS, (experiment, closed_before)).fetchall()
    variants = EXPERIMENTS[experiment]
    weights = EXPERIMENT_CONFIG[experiment]["weights"]
    if not rows:
        return {"experiment": experiment, "units": 0, "decision": "no data"}

    ids = [r[0] for r in rows]
    logged = [r[1] for r in rows]
    arm = [assign(experiment, d) for d in ids]  # intention to treat
    mismatch = sum(a != b for a, b in zip(arm, logged, strict=True)) / len(rows)
    y = np.array([float(r[6]) for r in rows])
    treated = np.array([a == variants[1] for a in arm])
    counts = tuple(int(sum(a == v for a in arm)) for v in variants)
    srm = srm_test(counts, weights)

    fixed = difference(y[~treated], y[treated], plan["alpha"])
    x = np.column_stack(
        [
            _one_hot([r[3] for r in rows]),
            _one_hot([r[4] for r in rows]),
            [float(r[5]) for r in rows],
        ]
    )
    adjusted = regression_adjusted(y, treated, x, plan["alpha"])

    # Daily looks in exposure order, as the experiment would have been monitored.
    seq = SequentialTest(plan["tau"] ** 2, plan["alpha"])
    days = [r[2].date() for r in rows]
    history = []
    for day in sorted(set(days)):
        upto = np.array([d <= day for d in days])
        c, t = y[upto & ~treated], y[upto & treated]
        look = seq.update(c.sum(), c.sum(), len(c), t.sum(), t.sum(), len(t))
        history.append({"date": day.isoformat(), **asdict(look)})

    # Guardrails.
    runs = conn.execute(RUNS_AFTER, (plan["window_hours"], experiment, closed_before)).fetchall()
    arm_of = dict(zip(ids, arm, strict=True))
    fail = Counter((arm_of[d], s == "failed") for d, s in runs if d in arm_of)
    failure_rate = {
        v: fail[(v, True)] / max(fail[(v, True)] + fail[(v, False)], 1) for v in variants
    }
    lcp = conn.execute(LCP_AFTER, (experiment, closed_before)).fetchall()
    lcp_p75 = {
        v: (
            float(np.percentile(vals, 75))
            if (vals := [x for d, x in lcp if arm_of.get(d) == v])
            else None
        )
        for v in variants
    }
    guardrails = {
        "srm_ok": not srm.mismatch,
        "assignment_ok": mismatch <= plan["max_assignment_mismatch"],
        "failure_rate_ok": failure_rate[variants[1]] - failure_rate[variants[0]]
        <= plan["guardrail_failure_rate_points"],
        "lcp_ok": all(v is None or v < plan["guardrail_lcp_p75_ms"] for v in lcp_p75.values()),
    }

    n_min = min(counts)
    if not all(guardrails.values()):
        decision = "keep control: guardrail breached" if guardrails["srm_ok"] else "invalid: SRM"
    elif seq.rejected and seq.lo > 0:
        decision = "ship treatment"
    elif seq.rejected and seq.hi < 0:
        decision = "keep control"
    elif n_min >= plan["max_units_per_arm"] or (days[-1] - days[0]).days >= plan["max_days"]:
        decision = "inconclusive: maximum reached"
    else:
        decision = "continue"

    return {
        "experiment": experiment,
        "as_of": now.isoformat(timespec="seconds"),
        "units": len(rows),
        "units_per_arm": dict(zip(variants, counts, strict=True)),
        "assignment_mismatch_rate": mismatch,
        "srm": {"chi2": srm.chi2, "p_value": srm.p_value},
        "primary_metric": "activated within 24 h of first exposure (server run log)",
        "fixed_horizon": asdict(fixed),
        "regression_adjusted": {
            "diff": adjusted.diff,
            "ci": adjusted.ci,
            "variance_reduction": adjusted.variance_reduction,
        },
        "sequential": {
            "tau": plan["tau"],
            "always_valid_p": seq.p_value,
            "confidence_sequence": [seq.lo, seq.hi],
            "looks": history,
        },
        "guardrails": {
            **guardrails,
            "demo_failure_rate": failure_rate,
            "lcp_p75_ms": lcp_p75,
        },
        "progress": {
            "max_units_per_arm": plan["max_units_per_arm"],
            "share_of_max": round(n_min / plan["max_units_per_arm"], 4),
        },
        "decision": decision,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--experiment", default="onboarding_v1")
    ap.add_argument("--dsn", required=True)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--as-of", type=datetime.fromisoformat)
    args = ap.parse_args(argv)
    with psycopg.connect(args.dsn) as conn:
        result = analyze(conn, args.experiment, args.as_of)
    text = json.dumps(result, indent=2, default=str) + "\n"
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(text)
    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
