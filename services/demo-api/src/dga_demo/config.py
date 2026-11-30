"""Service settings, read from DGA_* environment variables."""

from __future__ import annotations

import math
import os
import secrets
from functools import cached_property
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def available_cpus(cpu_max: Path = Path("/sys/fs/cgroup/cpu.max")) -> int:
    """CPUs this process may use: its affinity mask, capped by a cgroup v2 CPU quota.

    `docker run --cpus 2` sets a quota, not an affinity mask, so os.cpu_count() and the mask
    still report every host CPU; sizing a thread pool from them oversubscribes the container.
    """
    n = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count() or 1
    try:
        quota, period = cpu_max.read_text().split()
        if quota != "max":
            n = min(n, max(1, math.ceil(int(quota) / int(period))))
    except (OSError, ValueError):
        pass
    return n


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="DGA_", env_file=None, extra="ignore")

    artifacts_dir: Path = Path("artifacts")
    service_version: str = "dev"

    # Persistence and analytics. Both are optional: without them the service still serves demos.
    database_url: str | None = None
    posthog_api_key: str | None = None
    posthog_host: str = "https://us.i.posthog.com"

    # Signed session tokens. Without a configured secret, tokens do not survive a restart.
    session_secret: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    session_ttl_s: int = 6 * 3600
    allowed_origins: list[str] = ["http://localhost:26300"]
    trust_proxy_headers: bool = False

    # Abuse limits: per session token bucket, and per client address for new sessions.
    runs_burst: int = 20
    runs_per_s: float = 0.5
    sessions_burst: int = 20
    sessions_per_s: float = 0.2

    # Latency budget and execution. A request is shed when work is queued ahead of it and its
    # estimated time to result exceeds budget_ms.
    budget_ms: float = 250.0
    request_timeout_s: float = 2.0
    # Execution strategy, switchable for the load-test comparison (loadtest/README.md):
    #   threadpool  one request per call, one worker per CPU (the default: it held the most
    #               sessions within the SLO, see the README's load-test table)
    #   batched     micro-batches in worker threads (embed/search *_max_batch, *_max_wait_ms,
    #               *_inflight apply only here)
    #   inline      model calls on the event loop (the naive baseline)
    inference_mode: str = Field(default="threadpool", pattern="^(batched|threadpool|inline)$")
    threadpool_workers: int = Field(default_factory=available_cpus)
    # ONNX Runtime intra-op threads per embedding call. One, with one worker per CPU, avoids
    # oversubscription; raise it only for inline or batched mode.
    embed_threads: int = 1
    embed_max_batch: int = 16
    embed_max_wait_ms: float = 2.0
    embed_inflight: int = 1
    search_max_batch: int = 16
    search_max_wait_ms: float = 1.0
    search_inflight: int = 1
    quantize_threads: int = 1
    cache_entries: int = 2048
    # Reject requests whose estimated wait exceeds budget_ms (503 + Retry-After).
    admission_control: bool = True

    @cached_property
    def artifacts(self) -> Path:
        return self.artifacts_dir.resolve()
