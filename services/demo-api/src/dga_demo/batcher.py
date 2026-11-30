"""Micro-batching with admission control for CPU-bound model calls.

Requests are queued and grouped into batches of up to `max_batch`, waiting at most `max_wait_ms`
for a batch to fill. Each batch runs in a worker thread (ONNX Runtime, NumPy, FAISS and BM25
release the GIL), so the event loop never blocks on inference. Up to `max_inflight` batches run
at once.

Admission control: before queueing, the batcher estimates when the new request would finish.
If that exceeds the latency budget, it is rejected immediately with `Overloaded` (the API turns
this into 503 + Retry-After) instead of joining a queue it cannot clear in time. Requests whose
deadline passes while queued are dropped before they use any CPU.

A request that would start at once (a worker is free and nothing is queued ahead of it) is
always admitted, whatever the moving average says. Rejecting it cannot shorten anyone's wait,
and serving it is the only way the average learns that load has dropped. Without this rule a
few slow batches can push the average over the budget, after which every request is rejected,
no batch completes, and the average never comes back down: the load tests found a stage stuck
like that for the rest of a run.
"""

from __future__ import annotations

import asyncio
import contextlib
import math
import time
from collections import deque
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass


class Overloaded(Exception):
    """The request would miss its latency budget; retry after `retry_after_s`."""

    def __init__(self, batcher: str, estimated_ms: float, retry_after_s: float) -> None:
        super().__init__(f"{batcher}: estimated wait {estimated_ms:.0f} ms exceeds budget")
        self.batcher = batcher
        self.estimated_ms = estimated_ms
        self.retry_after_s = retry_after_s


class DeadlineExceeded(Exception):
    """The request's deadline passed before its batch started."""


@dataclass(frozen=True, slots=True)
class BatchInfo:
    batch_size: int
    queue_ms: float
    compute_ms: float


@dataclass(slots=True)
class _Item[T, R]:
    payload: T
    future: asyncio.Future[tuple[R, BatchInfo]]
    enqueued: float
    deadline: float


@dataclass(frozen=True, slots=True)
class BatcherStats:
    queued: int
    inflight: int
    ewma_batch_ms: float | None
    estimated_wait_ms: float


class MicroBatcher[T, R]:
    def __init__(
        self,
        name: str,
        fn: Callable[[Sequence[T]], Sequence[R]],
        *,
        max_batch: int = 16,
        max_wait_ms: float = 2.0,
        max_inflight: int = 1,
        max_queue: int = 1024,
        budget_ms: float = 250.0,
        on_batch: Callable[[str, BatchInfo], None] | None = None,
    ) -> None:
        if max_batch < 1 or max_inflight < 1:
            raise ValueError("max_batch and max_inflight must be >= 1")
        self.name = name
        self._fn = fn
        self.max_batch = max_batch
        self.max_wait_s = max_wait_ms / 1000.0
        self.max_inflight = max_inflight
        self.max_queue = max_queue
        self.budget_ms = budget_ms
        self._on_batch = on_batch
        self._queue: deque[_Item[T, R]] = deque()
        self._has_items = asyncio.Event()
        self._full = asyncio.Event()
        self._slots = asyncio.Semaphore(max_inflight)
        self._inflight = 0
        self._ewma_ms: float | None = None
        self._executor = ThreadPoolExecutor(max_inflight, thread_name_prefix=f"batch-{name}")
        self._task: asyncio.Task[None] | None = None
        self._batches: set[asyncio.Task[None]] = set()

    # ------------------------------------------------------------------ lifecycle

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run(), name=f"batcher-{self.name}")

    async def stop(self) -> None:
        """Stop accepting work, fail queued requests, and wait for running batches."""
        if self._task is not None:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task
            self._task = None
        while self._queue:
            item = self._queue.popleft()
            if not item.future.done():
                item.future.set_exception(Overloaded(self.name, 0.0, 1.0))
        if self._batches:
            await asyncio.gather(*self._batches, return_exceptions=True)
        self._executor.shutdown(wait=True)

    # ------------------------------------------------------------------ admission

    def estimated_wait_ms(self) -> float:
        """Expected time a request submitted now waits before its batch starts.

        The request joins the batch at index len(queue) // max_batch. That batch starts at once
        if a worker is free for it; otherwise it waits for enough batches to complete, which
        happens `max_inflight` at a time, one moving-average batch time apart, with the running
        batches half done on average. Before the first batch completes there is no estimate.
        """
        if self._ewma_ms is None:
            return 0.0
        free = self.max_inflight - self._inflight
        completions = len(self._queue) // self.max_batch + 1 - free
        if completions <= 0:
            return 0.0
        return (math.ceil(completions / self.max_inflight) - 0.5) * self._ewma_ms

    def estimated_latency_ms(self, wait_ms: float | None = None) -> float:
        """Expected time until a request submitted now has its result."""
        wait = self.estimated_wait_ms() if wait_ms is None else wait_ms
        return wait + self.max_wait_s * 1000.0 + (self._ewma_ms or 0.0)

    def stats(self) -> BatcherStats:
        return BatcherStats(
            len(self._queue), self._inflight, self._ewma_ms, self.estimated_wait_ms()
        )

    async def submit(
        self, payload: T, *, timeout_s: float, budget_ms: float | None = None
    ) -> tuple[R, BatchInfo]:
        """Queue one request and wait for its result.

        `budget_ms` overrides the batcher's budget for this request, for example with the time
        left after an earlier pipeline stage.
        """
        if self._task is None:
            raise RuntimeError(f"batcher {self.name} is not started")
        wait = self.estimated_wait_ms()
        estimate = self.estimated_latency_ms(wait)
        budget = self.budget_ms if budget_ms is None else budget_ms
        # Shed only when work is ahead of this request (see the module docstring).
        if len(self._queue) >= self.max_queue or (wait > 0 and estimate > budget):
            retry = max(0.5, min(5.0, estimate / 1000.0))
            raise Overloaded(self.name, estimate, retry)
        loop = asyncio.get_running_loop()
        now = time.perf_counter()
        item: _Item[T, R] = _Item(payload, loop.create_future(), now, now + timeout_s)
        self._queue.append(item)
        self._has_items.set()
        if len(self._queue) >= self.max_batch:
            self._full.set()
        try:
            return await asyncio.wait_for(asyncio.shield(item.future), timeout_s)
        except TimeoutError:
            item.future.cancel()
            raise DeadlineExceeded(f"{self.name}: no result within {timeout_s:.3f} s") from None

    # ------------------------------------------------------------------ worker

    async def _run(self) -> None:
        while True:
            if not self._queue:
                self._has_items.clear()
                await self._has_items.wait()
            await self._slots.acquire()
            # Give the batch a chance to fill, measured from when its oldest request arrived.
            if self._queue and len(self._queue) < self.max_batch and self.max_wait_s > 0:
                remaining = self.max_wait_s - (time.perf_counter() - self._queue[0].enqueued)
                if remaining > 0:
                    self._full.clear()
                    with contextlib.suppress(TimeoutError):
                        await asyncio.wait_for(self._full.wait(), remaining)
            batch = self._take()
            if not batch:
                self._slots.release()
                continue
            self._inflight += 1
            task = asyncio.create_task(self._execute(batch))
            self._batches.add(task)
            task.add_done_callback(self._batches.discard)

    def _take(self) -> list[_Item[T, R]]:
        now = time.perf_counter()
        batch: list[_Item[T, R]] = []
        while self._queue and len(batch) < self.max_batch:
            item = self._queue.popleft()
            if item.future.done():  # cancelled by its caller
                continue
            if now >= item.deadline:
                item.future.set_exception(DeadlineExceeded(f"{self.name}: expired in queue"))
                continue
            batch.append(item)
        if len(self._queue) < self.max_batch:
            self._full.clear()
        return batch

    async def _execute(self, batch: list[_Item[T, R]]) -> None:
        loop = asyncio.get_running_loop()
        started = time.perf_counter()
        try:
            results = await loop.run_in_executor(
                self._executor, self._fn, [i.payload for i in batch]
            )
            if len(results) != len(batch):
                raise RuntimeError(f"{self.name}: {len(results)} results for {len(batch)} inputs")
        except Exception as exc:
            for item in batch:
                if not item.future.done():
                    item.future.set_exception(exc)
            return
        finally:
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self._ewma_ms = (
                elapsed_ms if self._ewma_ms is None else 0.8 * self._ewma_ms + 0.2 * elapsed_ms
            )
            self._inflight -= 1
            self._slots.release()
        for item, result in zip(batch, results, strict=True):
            info = BatchInfo(len(batch), (started - item.enqueued) * 1000.0, elapsed_ms)
            if not item.future.done():
                item.future.set_result((result, info))
        if self._on_batch is not None:
            self._on_batch(self.name, BatchInfo(len(batch), 0.0, elapsed_ms))
