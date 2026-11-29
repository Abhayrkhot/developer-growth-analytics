"""Authoritative log of demo runs in Postgres (app.demo_runs).

Activation is counted from this table, not from browser events, so it is immune to ad blockers.
Writes never sit on the request path: records go into a bounded buffer and a background task
inserts them in batches. If the database is slow or down the buffer fills and new records are
dropped and counted, so a database problem degrades analytics, never the demo.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import deque
from dataclasses import astuple, dataclass
from datetime import datetime

import asyncpg

log = logging.getLogger(__name__)

INSERT = """
insert into app.demo_runs (
  run_id, session_id, distinct_id, demo, input_kind, status, error_kind,
  latency_ms, queue_ms, batch_size, cache_hit, service_version, created_at
) values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10, $11, $12, $13)
on conflict (run_id) do nothing
"""


@dataclass(frozen=True, slots=True)
class RunRecord:
    run_id: str
    session_id: str
    distinct_id: str
    demo: str
    input_kind: str
    status: str
    error_kind: str | None
    latency_ms: float
    queue_ms: float | None
    batch_size: int | None
    cache_hit: bool
    service_version: str
    created_at: datetime


class RunLog:
    def __init__(
        self,
        dsn: str,
        *,
        max_buffer: int = 20_000,
        batch: int = 500,
        interval_s: float = 0.5,
    ) -> None:
        self.dsn = dsn
        self.max_buffer = max_buffer
        self.batch = batch
        self.interval_s = interval_s
        self.dropped = 0
        self.written = 0
        self._buffer: deque[RunRecord] = deque()
        self._pool: asyncpg.Pool | None = None
        self._task: asyncio.Task[None] | None = None
        self._wake = asyncio.Event()

    async def start(self) -> None:
        self._pool = await asyncpg.create_pool(self.dsn, min_size=1, max_size=2, timeout=5)
        self._task = asyncio.create_task(self._run(), name="runlog")

    def record(self, rec: RunRecord) -> None:
        if len(self._buffer) >= self.max_buffer:
            self.dropped += 1
            return
        self._buffer.append(rec)
        if len(self._buffer) >= self.batch:
            self._wake.set()

    @property
    def pending(self) -> int:
        return len(self._buffer)

    async def _run(self) -> None:
        backoff = self.interval_s
        while True:
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), backoff)
            self._wake.clear()
            try:
                while self._buffer:
                    await self.flush_once()
                backoff = self.interval_s
            except (OSError, asyncpg.PostgresError) as exc:
                log.warning("run log flush failed (%d pending): %s", len(self._buffer), exc)
                backoff = min(backoff * 2, 30.0)

    async def flush_once(self) -> int:
        if self._pool is None or not self._buffer:
            return 0
        rows = [self._buffer.popleft() for _ in range(min(self.batch, len(self._buffer)))]
        try:
            async with self._pool.acquire() as conn:
                await conn.executemany(INSERT, [astuple(r) for r in rows])
        except (
            asyncpg.exceptions.IntegrityConstraintViolationError,
            asyncpg.exceptions.DataError,
        ) as exc:
            # Bad data will never insert: drop the batch instead of retrying it forever.
            self.dropped += len(rows)
            log.error("run log: dropped %d rows that violate the schema: %s", len(rows), exc)
            return 0
        except BaseException:
            # Connection trouble: put the rows back at the front so nothing is lost.
            self._buffer.extendleft(reversed(rows))
            raise
        self.written += len(rows)
        return len(rows)

    async def stop(self, timeout_s: float = 5.0) -> None:
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
        try:
            async with asyncio.timeout(timeout_s):
                while self._buffer:
                    await self.flush_once()
        except (TimeoutError, OSError, asyncpg.PostgresError) as exc:
            log.warning("run log: %d records not written at shutdown: %s", len(self._buffer), exc)
        if self._pool is not None:
            await self._pool.close()

    async def ping(self) -> bool:
        if self._pool is None:
            return False
        try:
            async with self._pool.acquire(timeout=1) as conn:
                await conn.fetchval("select 1")
            return True
        except (OSError, TimeoutError, asyncpg.PostgresError):
            return False
