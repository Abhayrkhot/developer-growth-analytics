"""Run log against a real Postgres. Set DGA_TEST_DATABASE_URL (migrations applied) to run."""

from __future__ import annotations

import asyncio
import os
import uuid
from dataclasses import replace
from datetime import UTC, datetime

import pytest
from dga_demo.runlog import RunLog, RunRecord


def rec(**kw: object) -> RunRecord:
    base = RunRecord(
        run_id=str(uuid.uuid4()),
        session_id=str(uuid.uuid4()),
        distinct_id="visitor-1",
        demo="router",
        input_kind="example",
        status="succeeded",
        error_kind=None,
        latency_ms=12.5,
        queue_ms=1.5,
        batch_size=4,
        cache_hit=False,
        service_version="test",
        created_at=datetime.now(UTC),
    )
    return replace(base, **kw)  # type: ignore[arg-type]


@pytest.fixture
async def db_url() -> str:
    url = os.environ.get("DGA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("DGA_TEST_DATABASE_URL not set")
    import asyncpg

    conn = await asyncpg.connect(url)
    await conn.execute("truncate app.demo_runs")
    await conn.close()
    return url


async def _count(url: str) -> int:
    import asyncpg

    conn = await asyncpg.connect(url)
    try:
        return int(await conn.fetchval("select count(*) from app.demo_runs"))
    finally:
        await conn.close()


async def test_writes_in_batches_and_ignores_duplicates(db_url: str) -> None:
    log = RunLog(db_url, batch=10, interval_s=0.05)
    await log.start()
    records = [rec() for _ in range(25)]
    for r in records:
        log.record(r)
    log.record(records[0])  # a retried run id is ignored, not an error
    await asyncio.sleep(0.5)
    await log.stop()
    assert await _count(db_url) == 25
    assert log.written == 26
    assert log.dropped == 0


async def test_rows_that_violate_the_schema_are_dropped_not_retried(db_url: str) -> None:
    log = RunLog(db_url, batch=5, interval_s=0.05)
    await log.start()
    log.record(rec(status="failed", error_kind=None))  # violates the status/error_kind check
    await asyncio.sleep(0.3)
    log.record(rec())
    await asyncio.sleep(0.3)
    await log.stop()
    assert log.dropped == 1
    assert await _count(db_url) == 1


async def test_failed_runs_are_recorded(db_url: str) -> None:
    log = RunLog(db_url, interval_s=0.05)
    await log.start()
    log.record(rec(status="failed", error_kind="overloaded", queue_ms=None, batch_size=None))
    await log.stop()
    assert await _count(db_url) == 1


def test_full_buffer_drops_and_counts() -> None:
    log = RunLog("postgres://unused", max_buffer=3)
    for _ in range(5):
        log.record(rec())
    assert log.pending == 3
    assert log.dropped == 2
