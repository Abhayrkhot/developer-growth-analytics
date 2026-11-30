"""End to end: simulated traffic -> raw tables -> dbt -> marts, checked against ground truth.

SIMULATED DATA (dga_analytics.simulate). This verifies the SQL, not any claim about readers.
"""

from __future__ import annotations

import subprocess
from datetime import timedelta
from pathlib import Path
from typing import Any

import psycopg
import pytest
from dga_analytics.simulate import SimConfig, load, simulate
from dga_events.assignment import assign

DBT_DIR = Path(__file__).resolve().parents[1] / "dbt"


def dbt(env: dict[str, str], *args: str) -> None:
    proc = subprocess.run(
        ["dbt", *args, "--project-dir", str(DBT_DIR), "--profiles-dir", str(DBT_DIR)],
        env=env,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0, proc.stdout[-4000:] + proc.stderr[-2000:]


def test_marts_match_ground_truth(db: psycopg.Connection[Any], dbt_env: dict[str, str]) -> None:
    sim = simulate(SimConfig(visitors=3000, seed=7))
    load(db, sim)
    dbt(dbt_env, "build", "--quiet")

    truth = {t.distinct_id: t for t in sim.truth}

    # Activation per visitor equals the simulator's record, including blocked visitors.
    rows = db.execute(
        "select distinct_id, activated, client_events_missing from analytics.fct_visitor_funnel"
    ).fetchall()
    activated = {r[0]: r[1] for r in rows}
    active_truth = {d for d, t in truth.items() if t.activated}
    assert {d for d, a in activated.items() if a} == active_truth
    # Blocked visitors are in the funnel only if they ran a demo (the server saw them).
    seen = set(activated)
    for d, t in truth.items():
        if t.blocked:
            assert (d in seen) == (t.runs_succeeded + t.runs_failed > 0)
        else:
            assert d in seen

    # Experiment units: tracked, exposed visitors, with the arm the hash assigns.
    units = db.execute(
        "select distinct_id, variant, variants_seen from analytics.fct_experiment_units"
    ).fetchall()
    expected = {d for d, t in truth.items() if t.exposed and not t.blocked}
    assert {u[0] for u in units} == expected
    assert all(u[1] == assign("onboarding_v1", u[0]) and u[2] == 1 for u in units)

    # Outcome window: a successful run within 24 h of the first exposure, recomputed from rows.
    first_exposure: dict[str, Any] = {}
    for _uuid, event, did, ts, _sid, _props in sim.events:
        if event == "experiment_exposed" and (
            did not in first_exposure or ts < first_exposure[did]
        ):
            first_exposure[did] = ts
    want = {
        did
        for (_rid, _sid, did, _demo, _kind, status, *_rest, created) in sim.runs
        if status == "succeeded"
        and did in first_exposure
        and first_exposure[did] <= created < first_exposure[did] + timedelta(hours=24)
    }
    got = {
        r[0]
        for r in db.execute(
            "select distinct_id from analytics.fct_experiment_units where outcome_activated"
        ).fetchall()
    }
    assert got == want

    # Coverage: client loss equals the share of server runs from blocking visitors.
    loss = db.execute("select client_loss_rate from analytics.fct_tracking_coverage").fetchone()
    blocked_runs = sum(t.runs_succeeded + t.runs_failed for t in sim.truth if t.blocked)
    all_runs = sum(t.runs_succeeded + t.runs_failed for t in sim.truth)
    assert float(loss[0]) == pytest.approx(blocked_runs / all_runs, abs=1e-4)

    # Channels: first touch classified as the simulator generated it.
    by_channel = dict(
        db.execute("select channel, visitors from analytics.fct_channel_activation").fetchall()
    )
    sim_channels: dict[str, int] = {}
    for t in sim.truth:
        if not t.blocked:
            name = {
                "hacker_news": "hacker_news",
                "reddit": "reddit",
                "newsletter": "email",
                "github": "github",
                "search": "search",
                "direct": "direct",
            }[t.channel]
            sim_channels[name] = sim_channels.get(name, 0) + 1
    assert by_channel == sim_channels


def test_warehouse_handles_an_empty_day(
    db: psycopg.Connection[Any], dbt_env: dict[str, str]
) -> None:
    dbt(dbt_env, "build", "--quiet")
    assert db.execute("select count(*) from analytics.fct_visitor_funnel").fetchone() == (0,)


def test_report_applies_the_preregistered_rule(
    db: psycopg.Connection[Any], dbt_env: dict[str, str]
) -> None:
    """SIMULATED: a large planted effect must be detected without SRM or assignment errors."""
    from datetime import UTC, datetime

    from dga_analytics.report import analyze

    sim = simulate(SimConfig(visitors=3000, seed=11))
    load(db, sim)
    dbt(dbt_env, "build", "--quiet")
    report = analyze(db, "onboarding_v1", now=datetime(2026, 12, 1, tzinfo=UTC))
    assert report["assignment_mismatch_rate"] == 0
    assert report["guardrails"]["srm_ok"]
    assert report["fixed_horizon"]["diff"] > 0.1
    assert report["sequential"]["confidence_sequence"][0] > 0
    assert report["decision"] == "ship treatment"
    # Units whose 24 h window has not closed are left out.
    late = analyze(db, "onboarding_v1", now=datetime(2026, 11, 5, tzinfo=UTC))
    assert late["units"] < report["units"]
