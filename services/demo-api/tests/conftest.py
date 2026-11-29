from __future__ import annotations

import os
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[3]


@pytest.fixture(scope="session")
def artifacts_dir() -> Path:
    """The built artifacts. Tests that need real models skip when they are not built."""
    root = Path(os.environ.get("DGA_ARTIFACTS_DIR", REPO / "artifacts"))
    if not (root / "manifest.json").exists():
        pytest.skip(f"artifacts not built at {root}")
    return root
