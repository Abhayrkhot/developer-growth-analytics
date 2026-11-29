from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
from dga_analytics.sync import PostHogConfig, PostHogQuery, sync
from dga_events import PLAN_VERSION

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
COMMON = {"schema_version": PLAN_VERSION, "page_path": "/posts/learned-llm-router"}


def row(event: str, props: dict[str, Any], minutes_ago: float) -> list[Any]:
    ts = (NOW - timedelta(minutes=minutes_ago)).strftime("%Y-%m-%dT%H:%M:%S.%fZ")
    return [str(uuid.uuid4()), event, "visitor-1", ts, json.dumps(props)]


class FakePostHog:
    """Serves HogQL pages from a fixed list of rows, honouring LIMIT/OFFSET and the window."""

    def __init__(self, rows: list[list[Any]]) -> None:
        self.rows = sorted(rows, key=lambda r: (r[3], r[0]))
        self.queries: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == "Bearer phx_test"
        q = json.loads(request.content)["query"]["query"]
        self.queries.append(q)
        start = q.split("toDateTime64('")[1].split("'")[0]
        end = q.split("toDateTime64('")[2].split("'")[0]
        limit = int(q.split("LIMIT ")[1].split()[0])
        offset = int(q.split("OFFSET ")[1].split()[0])
        fmt = "%Y-%m-%d %H:%M:%S.%f"
        lo = datetime.strptime(start, fmt).replace(tzinfo=UTC)
        hi = datetime.strptime(end, fmt).replace(tzinfo=UTC)
        hits = [
            r for r in self.rows if lo <= datetime.fromisoformat(r[3].replace("Z", "+00:00")) < hi
        ]
        return httpx.Response(200, json={"results": hits[offset : offset + limit]})


def source(fake: FakePostHog) -> PostHogQuery:
    client = httpx.Client(transport=httpx.MockTransport(fake.handler))
    return PostHogQuery(PostHogConfig("https://ph.test", "1", "phx_test"), client)


def test_sync_loads_validates_and_is_idempotent(db: psycopg.Connection[Any]) -> None:
    good = row(
        "article_viewed",
        {**COMMON, "slug": "a", "has_demo": True, "word_count": 10, "$session_id": "s1"},
        30,
    )
    pageview = row("$pageview", {"$current_url": "https://site.test/"}, 29)
    bad = row("article_viewed", {**COMMON, "slug": "a", "has_demo": "yes", "word_count": 10}, 28)
    late = row(
        "demo_impression", {**COMMON, "slug": "a", "demo": "router", "placement": "header"}, 0.5
    )  # inside the settle delay
    fake = FakePostHog([good, pageview, bad, late])

    first = sync(db, source(fake), now=NOW, page_size=2)
    assert (first.fetched, first.loaded, first.quarantined) == (3, 2, 1)
    assert first.pages == 2
    assert db.execute("select count(*) from raw.events").fetchone() == (2,)
    (errors,) = db.execute("select errors from raw.quarantine").fetchone()
    assert any("has_demo" in e for e in errors)
    assert db.execute(
        "select session_id from raw.events where event = 'article_viewed'"
    ).fetchone() == ("s1",)

    # A second run re-reads the overlap but inserts nothing new; the late event now settles.
    second = sync(db, source(fake), now=NOW + timedelta(minutes=5), page_size=2)
    assert second.loaded == 1
    assert db.execute("select count(*) from raw.events").fetchone() == (3,)
    (wm,) = db.execute("select watermark from raw.sync_state").fetchone()
    assert wm == datetime.fromisoformat(late[3].replace("Z", "+00:00"))
    assert second.window_start == wm - timedelta(minutes=15) or second.window_start < wm


def test_first_sync_reads_the_initial_window(db: psycopg.Connection[Any]) -> None:
    fake = FakePostHog([])
    result = sync(db, source(fake), now=NOW, initial=timedelta(days=7))
    assert result.window_start == NOW - timedelta(days=7)
    assert result.fetched == 0
    assert "event IN (" in fake.queries[0] and "'$pageview'" in fake.queries[0]
