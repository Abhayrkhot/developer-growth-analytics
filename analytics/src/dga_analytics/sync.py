"""Incremental sync of PostHog events into Postgres (raw.events).

Each run reads events in [watermark - overlap, now - settle) through PostHog's HogQL query API,
page by page, and inserts them keyed on PostHog's event UUID, so re-reading the overlap is a
no-op. The overlap catches events that reach PostHog late (ingestion lag, offline clients); the
settle delay avoids reading a window PostHog is still filling.

Plan events are validated against the tracking plan. Events that fail go to raw.quarantine with
the reasons, so a broken client release shows up as data, not as a silent drop. Collector
events ($pageview) are loaded as is.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import psycopg
from dga_events import EVENT_MODELS, check_payload

log = logging.getLogger(__name__)

SOURCE = "posthog"
COLLECTOR_EVENTS = ("$pageview",)
SYNCED_EVENTS = tuple(sorted(EVENT_MODELS)) + COLLECTOR_EVENTS


@dataclass(frozen=True)
class PostHogConfig:
    host: str  # app host, e.g. https://us.posthog.com (not the ingestion host)
    project_id: str
    api_key: str  # personal API key with query:read


@dataclass(frozen=True)
class SyncResult:
    window_start: datetime
    window_end: datetime
    fetched: int
    loaded: int
    quarantined: int
    pages: int


def _ts(value: Any) -> datetime:
    """Parse the timestamps HogQL returns ('2026-11-28T10:00:00.123000Z' or with a space)."""
    text = str(value).replace(" ", "T")
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


def _fmt(dt: datetime) -> str:
    return dt.astimezone(UTC).strftime("%Y-%m-%d %H:%M:%S.%f")


class PostHogQuery:
    def __init__(self, config: PostHogConfig, client: httpx.Client | None = None) -> None:
        self.config = config
        self.client = client or httpx.Client(timeout=60)

    def pages(
        self, start: datetime, end: datetime, page_size: int = 5000
    ) -> Iterator[list[list[Any]]]:
        events = ", ".join(f"'{e}'" for e in SYNCED_EVENTS)  # names come from the plan
        offset = 0
        while True:
            query = (
                "SELECT uuid, event, distinct_id, timestamp, properties "
                "FROM events "
                f"WHERE timestamp >= toDateTime64('{_fmt(start)}', 6, 'UTC') "
                f"AND timestamp < toDateTime64('{_fmt(end)}', 6, 'UTC') "
                f"AND event IN ({events}) "
                f"ORDER BY timestamp ASC, uuid ASC LIMIT {page_size} OFFSET {offset}"
            )
            res = self.client.post(
                f"{self.config.host.rstrip('/')}/api/projects/{self.config.project_id}/query/",
                headers={"Authorization": f"Bearer {self.config.api_key}"},
                json={"query": {"kind": "HogQLQuery", "query": query}, "name": "dga_sync"},
            )
            res.raise_for_status()
            rows: list[list[Any]] = res.json().get("results") or []
            if rows:
                yield rows
            if len(rows) < page_size:
                return
            offset += page_size


def _split(row: list[Any]) -> tuple[tuple[Any, ...], tuple[Any, ...] | None]:
    """One HogQL row -> (raw.events row, raw.quarantine row or None)."""
    uuid, event, distinct_id, ts, props = row
    properties = json.loads(props) if isinstance(props, str) else dict(props or {})
    when = _ts(ts)
    session_id = properties.get("$session_id")
    if event in EVENT_MODELS:
        check = check_payload(event, properties)
        if not check.ok:
            return (), (uuid, event, distinct_id, when, json.dumps(properties), check.errors)
    return (uuid, event, distinct_id, when, session_id, json.dumps(properties)), None


INSERT_EVENT = """
insert into raw.events (uuid, event, distinct_id, ts, session_id, properties)
values (%s, %s, %s, %s, %s, %s::jsonb) on conflict (uuid) do nothing
"""
INSERT_QUARANTINE = """
insert into raw.quarantine (uuid, event, distinct_id, ts, properties, errors)
values (%s, %s, %s, %s, %s::jsonb, %s) on conflict (uuid) do nothing
"""


def sync(
    conn: psycopg.Connection[Any],
    source: PostHogQuery,
    *,
    now: datetime | None = None,
    overlap: timedelta = timedelta(minutes=15),
    settle: timedelta = timedelta(minutes=1),
    initial: timedelta = timedelta(days=30),
    page_size: int = 5000,
) -> SyncResult:
    now = now or datetime.now(UTC)
    with conn.cursor() as cur:
        cur.execute("select watermark from raw.sync_state where source = %s", (SOURCE,))
        row = cur.fetchone()
    watermark: datetime | None = row[0] if row else None
    start = (watermark - overlap) if watermark else (now - initial)
    end = now - settle
    fetched = loaded = quarantined = pages = 0
    newest = watermark
    for page in source.pages(start, end, page_size):
        pages += 1
        fetched += len(page)
        events, bad = [], []
        for r in page:
            ok, q = _split(r)
            if q is not None:
                bad.append(q)
            else:
                events.append(ok)
        with conn.transaction(), conn.cursor() as cur:
            # rowcount is the rows actually inserted: re-read overlap rows are skipped.
            if events:
                cur.executemany(INSERT_EVENT, events)
                loaded += max(cur.rowcount, 0)
            if bad:
                cur.executemany(INSERT_QUARANTINE, bad)
                quarantined += max(cur.rowcount, 0)
        page_max = max(_ts(r[3]) for r in page)
        newest = page_max if newest is None else max(newest, page_max)
    with conn.transaction(), conn.cursor() as cur:
        cur.execute(
            """
            insert into raw.sync_state (source, watermark, last_loaded, last_quarantined)
            values (%s, %s, %s, %s)
            on conflict (source) do update set watermark = excluded.watermark,
              updated_at = now(), last_loaded = excluded.last_loaded,
              last_quarantined = excluded.last_quarantined
            """,
            (SOURCE, newest or start, loaded, quarantined),
        )
    log.info(
        "sync %s..%s: %d fetched, %d loaded, %d quarantined",
        start,
        end,
        fetched,
        loaded,
        quarantined,
    )
    return SyncResult(start, end, fetched, loaded, quarantined, pages)
