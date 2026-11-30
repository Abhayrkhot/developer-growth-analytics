"""Service settings, read from DGA_* environment variables."""

from __future__ import annotations

import secrets
from functools import cached_property
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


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

    # Latency budget and batching. A request is shed when its estimated wait exceeds the budget.
    budget_ms: float = 250.0
    request_timeout_s: float = 2.0
    embed_max_batch: int = 16
    embed_max_wait_ms: float = 2.0
    embed_inflight: int = 1
    embed_threads: int = 2
    search_max_batch: int = 16
    search_max_wait_ms: float = 1.0
    search_inflight: int = 1
    quantize_threads: int = 1
    cache_entries: int = 2048

    # Execution strategy, switchable for the load-test comparison:
    #   batched     micro-batches in worker threads (the production setting)
    #   threadpool  one request per call in a thread pool, no batching
    #   inline      model calls on the event loop (the naive baseline)
    inference_mode: str = Field(default="batched", pattern="^(batched|threadpool|inline)$")
    threadpool_workers: int = 4
    # Reject requests whose estimated wait exceeds budget_ms (503 + Retry-After).
    admission_control: bool = True

    @cached_property
    def artifacts(self) -> Path:
        return self.artifacts_dir.resolve()
