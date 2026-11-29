"""Synthetic traffic with known ground truth, for testing the warehouse end to end.

SIMULATED DATA. Nothing here describes real readers. It exists so the SQL models can be checked
against numbers that are known exactly: the generator records, per visitor, whether they truly
activated, and the tests compare the warehouse's answers with that record.

Each visitor gets a channel, lands on an article, and is assigned an experiment arm by the same
hash the site uses. Their journey (demo impression, interaction, run request, server outcome,
reading, copying code, repo clicks, shares) is drawn from per-arm probabilities. A share of
visitors block analytics: none of their browser events arrive, but their demo runs still reach
the service's run log, which is the reason activation is counted server side.
"""

from __future__ import annotations

import json
import random
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

from dga_events import PLAN_VERSION
from dga_events.assignment import assign

EXPERIMENT = "onboarding_v1"
POSTS = {
    "learned-llm-router": "router",
    "hybrid-retrieval-100k-wikipedia": "retrieval",
    "post-training-quantization-from-scratch": "quantize",
    "cuda-kernels-vs-cublas-flashattention": None,
}
CHANNELS = {  # name -> (weight, first-touch fields)
    "direct": (0.30, {}),
    "search": (0.25, {"r": "google.com"}),
    "hacker_news": (0.20, {"s": "hn", "m": "social", "r": "news.ycombinator.com"}),
    "reddit": (0.10, {"s": "reddit", "m": "social", "r": "reddit.com"}),
    "newsletter": (0.10, {"s": "newsletter", "m": "email", "c": "launch"}),
    "github": (0.05, {"r": "github.com"}),
}


@dataclass(frozen=True)
class ArmParams:
    p_impression: float
    p_interact: float  # given impression
    p_run: float  # given interaction
    p_success: float = 0.98


@dataclass(frozen=True)
class SimConfig:
    visitors: int = 4000
    days: int = 14
    seed: int = 0
    p_block: float = 0.25  # browsers that block analytics entirely
    p_return: float = 0.15  # a second session on another day
    arms: dict[str, ArmParams] = field(
        default_factory=lambda: {
            "control": ArmParams(0.55, 0.60, 0.75),
            "treatment": ArmParams(0.90, 0.62, 0.78),
        }
    )
    start: datetime = datetime(2026, 11, 1, tzinfo=UTC)


@dataclass
class Truth:
    distinct_id: str
    channel: str
    landing: str
    arm: str | None
    blocked: bool
    exposed: bool
    activated: bool
    runs_succeeded: int = 0
    runs_failed: int = 0


@dataclass
class SimOutput:
    events: list[tuple[Any, ...]]  # raw.events rows
    runs: list[tuple[Any, ...]]  # app.demo_runs rows
    truth: list[Truth]


def _weighted(rng: random.Random, options: dict[str, tuple[float, dict[str, str]]]) -> str:
    names = list(options)
    return rng.choices(names, weights=[options[n][0] for n in names])[0]


def simulate(cfg: SimConfig) -> SimOutput:
    rng = random.Random(cfg.seed)
    events: list[tuple[Any, ...]] = []
    runs: list[tuple[Any, ...]] = []
    truth: list[Truth] = []

    for i in range(cfg.visitors):
        did = str(uuid.UUID(int=rng.getrandbits(128), version=4))
        channel = _weighted(rng, CHANNELS)
        ft = {"l": "", **CHANNELS[channel][1]}
        landing = rng.choices(list(POSTS), weights=[3, 3, 3, 1])[0]
        ft["l"] = f"/posts/{landing}"
        demo = POSTS[landing]
        arm = assign(EXPERIMENT, did) if demo else None
        blocked = rng.random() < cfg.p_block
        t = cfg.start + timedelta(seconds=rng.uniform(0, cfg.days * 86400))
        rec = Truth(did, channel, landing, arm, blocked, exposed=False, activated=False)
        sessions = 2 if rng.random() < cfg.p_return else 1
        for s in range(sessions):
            sid = str(uuid.UUID(int=rng.getrandbits(128), version=4))
            if s == 1:
                t += timedelta(days=rng.uniform(1, 5))
            slug = landing if s == 0 else rng.choice(list(POSTS))
            demo = POSTS[slug]
            seq = _session(rng, cfg, did, sid, t, slug, demo, arm, ft, rec, runs, i)
            if not blocked:
                events.extend(seq)
        truth.append(rec)
    return SimOutput(events, runs, truth)


def _session(
    rng: random.Random,
    cfg: SimConfig,
    did: str,
    sid: str,
    start: datetime,
    slug: str,
    demo: str | None,
    arm: str | None,
    ft: dict[str, str],
    rec: Truth,
    runs: list[tuple[Any, ...]],
    visitor_index: int,
) -> list[tuple[Any, ...]]:
    out: list[tuple[Any, ...]] = []
    clock = start

    def emit(event: str, props: dict[str, Any], dt: float = 1.0) -> None:
        nonlocal clock
        clock += timedelta(seconds=dt)
        common: dict[str, Any] = {"schema_version": PLAN_VERSION, "page_path": f"/posts/{slug}"}
        for key, name in (
            ("s", "ft_source"),
            ("m", "ft_medium"),
            ("c", "ft_campaign"),
            ("r", "ft_referrer_domain"),
            ("l", "ft_landing_path"),
        ):
            if ft.get(key):
                common[name] = ft[key]
        if arm:
            common["exp_onboarding_v1"] = arm
        payload = {**common, **props, "$session_id": sid}
        out.append((str(uuid.uuid4()), event, did, clock, sid, json.dumps(payload)))

    emit("$pageview", {}, 0.1)
    emit("article_viewed", {"slug": slug, "has_demo": demo is not None, "word_count": 1600})
    if demo and arm:
        rec.exposed = True
        emit("experiment_exposed", {"experiment": EXPERIMENT, "variant": arm, "slug": slug}, 0.2)
        p = cfg.arms[arm]
        placement = "header" if arm == "treatment" else "inline"
        if rng.random() < p.p_impression:
            emit(
                "demo_impression",
                {"slug": slug, "demo": demo, "placement": placement},
                rng.uniform(2, 60),
            )
            if rng.random() < p.p_interact:
                emit(
                    "demo_interacted",
                    {"slug": slug, "demo": demo, "action": "choose_example"},
                    rng.uniform(1, 20),
                )
                if rng.random() < p.p_run:
                    for _ in range(1 + int(rng.random() < 0.4)):
                        run_id = str(uuid.uuid4())
                        kind = rng.choice(["example", "custom"])
                        emit(
                            "demo_run_requested",
                            {"slug": slug, "demo": demo, "run_id": run_id, "input_kind": kind},
                            rng.uniform(1, 15),
                        )
                        ok = rng.random() < p.p_success
                        runs.append(
                            (
                                run_id,
                                str(uuid.uuid4()),
                                did,
                                demo,
                                kind,
                                "succeeded" if ok else "failed",
                                None if ok else "overloaded",
                                round(rng.uniform(15, 250), 2),
                                1.0,
                                4,
                                kind == "example",
                                "sim",
                                clock + timedelta(milliseconds=120),
                            )
                        )
                        if ok:
                            rec.activated = True
                            rec.runs_succeeded += 1
                        else:
                            rec.runs_failed += 1
    if rng.random() < 0.35:
        emit(
            "article_read",
            {"slug": slug, "depth_pct": 70, "active_seconds": 95},
            rng.uniform(30, 240),
        )
    if rng.random() < 0.08:
        emit("code_copied", {"slug": slug, "block_index": 0, "language": "bash"})
    if rng.random() < 0.06:
        emit("repo_clicked", {"slug": slug, "repo": "Abhayrkhot/example", "placement": "footer"})
    if rng.random() < 0.02:
        emit("article_shared", {"slug": slug, "channel": "copy_link"})
    emit(
        "web_vital_reported",
        {"metric": "LCP", "value": round(rng.uniform(600, 2500), 1), "rating": "good"},
        0.5,
    )
    del visitor_index
    return out


def load(conn: Any, sim: SimOutput) -> None:
    """Write simulated rows to raw.events and app.demo_runs (tables must be empty)."""
    with conn.transaction(), conn.cursor() as cur:
        cur.executemany(
            "insert into raw.events (uuid, event, distinct_id, ts, session_id, properties) "
            "values (%s, %s, %s, %s, %s, %s::jsonb)",
            sim.events,
        )
        cur.executemany(
            "insert into app.demo_runs (run_id, session_id, distinct_id, demo, input_kind, "
            "status, error_kind, latency_ms, queue_ms, batch_size, cache_hit, service_version, "
            "created_at) values (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)",
            sim.runs,
        )
