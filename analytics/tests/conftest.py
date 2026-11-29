from __future__ import annotations

import os
from collections.abc import Iterator
from typing import Any
from urllib.parse import urlparse

import psycopg
import pytest


@pytest.fixture
def db() -> Iterator[psycopg.Connection[Any]]:
    """An empty warehouse (migrations applied). Set DGA_TEST_DATABASE_URL to run."""
    url = os.environ.get("DGA_TEST_DATABASE_URL")
    if not url:
        pytest.skip("DGA_TEST_DATABASE_URL not set")
    with psycopg.connect(url, autocommit=True) as conn:
        conn.execute("truncate raw.events, raw.quarantine, raw.sync_state, app.demo_runs")
        yield conn


@pytest.fixture
def dbt_env() -> dict[str, str]:
    url = urlparse(os.environ["DGA_TEST_DATABASE_URL"])
    return {
        **os.environ,
        "DGA_PG_HOST": url.hostname or "127.0.0.1",
        "DGA_PG_PORT": str(url.port or 5432),
        "DGA_PG_USER": url.username or "dga",
        "DGA_PG_PASSWORD": url.password or "",
        "DGA_PG_DB": url.path.lstrip("/"),
    }
