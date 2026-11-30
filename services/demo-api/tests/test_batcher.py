from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Sequence

import pytest
from dga_demo.batcher import DeadlineExceeded, MicroBatcher, Overloaded


def _doubler(calls: list[int], delay_s: float = 0.0):  # type: ignore[no-untyped-def]
    def fn(xs: Sequence[int]) -> list[int]:
        calls.append(len(xs))
        if delay_s:
            time.sleep(delay_s)
        return [x * 2 for x in xs]

    return fn


async def test_concurrent_requests_are_batched() -> None:
    calls: list[int] = []
    b: MicroBatcher[int, int] = MicroBatcher(
        "t", _doubler(calls, 0.01), max_batch=4, max_wait_ms=5, budget_ms=1e9
    )
    b.start()
    results = await asyncio.gather(*(b.submit(i, timeout_s=2) for i in range(10)))
    await b.stop()
    assert [r for r, _ in results] == [i * 2 for i in range(10)]
    assert sum(calls) == 10
    assert max(calls) == 4
    assert all(info.batch_size >= 1 for _, info in results)


async def test_single_request_waits_at_most_max_wait() -> None:
    calls: list[int] = []
    b: MicroBatcher[int, int] = MicroBatcher("t", _doubler(calls), max_batch=8, max_wait_ms=20)
    b.start()
    t0 = time.perf_counter()
    (result, info) = await b.submit(3, timeout_s=1)
    elapsed = time.perf_counter() - t0
    await b.stop()
    assert result == 6
    assert info.batch_size == 1
    assert 0.015 <= elapsed < 0.2


async def test_admission_control_sheds_when_budget_would_be_missed() -> None:
    calls: list[int] = []
    b: MicroBatcher[int, int] = MicroBatcher(
        "t", _doubler(calls, 0.05), max_batch=1, max_wait_ms=0, budget_ms=120
    )
    b.start()
    await b.submit(0, timeout_s=1)  # seeds the batch-time estimate (about 50 ms)
    outcomes = await asyncio.gather(
        *(b.submit(i, timeout_s=2) for i in range(10)), return_exceptions=True
    )
    await b.stop()
    shed = [o for o in outcomes if isinstance(o, Overloaded)]
    served = [o for o in outcomes if not isinstance(o, BaseException)]
    assert shed, "expected some requests to be rejected"
    assert served, "expected the head of the queue to be served"
    assert all(o.retry_after_s >= 0.5 for o in shed)
    assert sum(calls) == 1 + len(served)  # shed requests used no compute


async def test_idle_batcher_admits_after_a_stall() -> None:
    """A stall that pushes the moving average over the budget must not wedge the batcher."""
    delays = [0.3]  # the first call stalls, the rest are fast

    def fn(xs: Sequence[int]) -> list[int]:
        time.sleep(delays.pop() if delays else 0.002)
        return list(xs)

    b: MicroBatcher[int, int] = MicroBatcher("t", fn, max_batch=1, max_wait_ms=0, budget_ms=100)
    b.start()
    await b.submit(0, timeout_s=2)
    assert (b.stats().ewma_batch_ms or 0) > 100  # every request would look over budget
    for i in range(1, 21):
        assert (await b.submit(i, timeout_s=1))[0] == i  # idle, so admitted
    assert (b.stats().ewma_batch_ms or 0) < 100  # and the average recovered
    await b.stop()


async def test_backlog_is_still_shed_while_the_average_is_high() -> None:
    gate = threading.Event()
    calls: list[int] = []

    def fn(xs: Sequence[int]) -> list[int]:
        calls.append(len(xs))
        if len(calls) > 1:
            gate.wait(1)
        else:
            time.sleep(0.2)
        return list(xs)

    b: MicroBatcher[int, int] = MicroBatcher("t", fn, max_batch=1, max_wait_ms=0, budget_ms=100)
    b.start()
    await b.submit(0, timeout_s=2)  # average about 200 ms
    running = asyncio.create_task(b.submit(1, timeout_s=2))  # a free worker: admitted
    await asyncio.sleep(0.02)
    with pytest.raises(Overloaded):
        await b.submit(2, timeout_s=2)  # would queue behind a 200 ms batch
    gate.set()
    assert (await running)[0] == 1
    await b.stop()


async def test_expired_requests_are_dropped_before_running() -> None:
    calls: list[int] = []
    gate = threading.Event()

    def slow(xs: Sequence[int]) -> list[int]:
        calls.append(len(xs))
        gate.wait(1)
        return list(xs)

    b: MicroBatcher[int, int] = MicroBatcher("t", slow, max_batch=1, max_wait_ms=0, budget_ms=1e9)
    b.start()
    first = asyncio.create_task(b.submit(1, timeout_s=2))
    await asyncio.sleep(0.02)
    with pytest.raises(DeadlineExceeded):
        await b.submit(2, timeout_s=0.05)  # queued behind the blocked batch, expires there
    gate.set()
    assert (await first)[0] == 1
    await asyncio.sleep(0.05)
    await b.stop()
    assert calls == [1]


async def test_errors_fail_the_batch_but_not_the_batcher() -> None:
    def flaky(xs: Sequence[int]) -> list[int]:
        if 13 in xs:
            raise RuntimeError("boom")
        return list(xs)

    b: MicroBatcher[int, int] = MicroBatcher("t", flaky, max_batch=1, max_wait_ms=0)
    b.start()
    with pytest.raises(RuntimeError, match="boom"):
        await b.submit(13, timeout_s=1)
    assert (await b.submit(7, timeout_s=1))[0] == 7
    await b.stop()


async def test_inflight_batches_run_in_parallel() -> None:
    calls: list[int] = []
    b: MicroBatcher[int, int] = MicroBatcher(
        "t", _doubler(calls, 0.1), max_batch=1, max_wait_ms=0, max_inflight=4, budget_ms=1e9
    )
    b.start()
    t0 = time.perf_counter()
    await asyncio.gather(*(b.submit(i, timeout_s=2) for i in range(4)))
    elapsed = time.perf_counter() - t0
    await b.stop()
    assert elapsed < 0.3  # four 100 ms batches overlapped, not 400 ms in series


async def test_stop_fails_queued_requests() -> None:
    gate = threading.Event()

    def blocked(xs: Sequence[int]) -> list[int]:
        gate.wait(1)
        return list(xs)

    b: MicroBatcher[int, int] = MicroBatcher("t", blocked, max_batch=1, max_wait_ms=0)
    b.start()
    running = asyncio.create_task(b.submit(1, timeout_s=2))
    await asyncio.sleep(0.02)
    queued = asyncio.create_task(b.submit(2, timeout_s=2))
    await asyncio.sleep(0.02)
    stopping = asyncio.create_task(b.stop())
    await asyncio.sleep(0.02)
    gate.set()
    await stopping
    assert (await running)[0] == 1
    with pytest.raises(Overloaded):
        await queued


async def test_submit_requires_start() -> None:
    b: MicroBatcher[int, int] = MicroBatcher("t", lambda xs: list(xs))
    with pytest.raises(RuntimeError, match="not started"):
        await b.submit(1, timeout_s=1)
