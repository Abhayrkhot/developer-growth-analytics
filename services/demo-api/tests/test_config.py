from __future__ import annotations

import os
from pathlib import Path

import pytest
from dga_demo.config import Settings, available_cpus


def _visible() -> int:
    return len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1


@pytest.mark.parametrize(
    ("cpu_max", "expected"),
    [
        ("200000 100000\n", 2),  # docker run --cpus 2
        ("150000 100000\n", 2),  # a fractional quota rounds up
        ("50000 100000\n", 1),
        ("max 100000\n", None),  # no quota: the affinity mask
        ("garbage\n", None),
    ],
)
def test_available_cpus_honours_the_cgroup_quota(
    tmp_path: Path, cpu_max: str, expected: int | None
) -> None:
    f = tmp_path / "cpu.max"
    f.write_text(cpu_max)
    assert available_cpus(f) == min(expected or _visible(), _visible())


def test_available_cpus_without_cgroup_file(tmp_path: Path) -> None:
    assert available_cpus(tmp_path / "missing") == _visible()


def test_defaults_are_the_measured_best_strategy() -> None:
    s = Settings(session_secret="test-secret-at-least-16")
    assert s.inference_mode == "threadpool"
    assert s.embed_threads == 1
    assert 1 <= s.threadpool_workers <= _visible()
