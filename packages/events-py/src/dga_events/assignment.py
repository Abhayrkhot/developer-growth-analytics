"""Deterministic experiment assignment, identical to packages/events/src/assignment.ts.

bucket = first 8 bytes of sha256("<experiment>:<salt>:<unit>") as a big-endian integer / 2^64,
compared with the cumulative variant weights. The analysis recomputes every visitor's arm with
this function and flags any exposure logged under a different arm.
"""

from __future__ import annotations

import hashlib

from dga_events.generated import EXPERIMENT_CONFIG, EXPERIMENTS


def bucket(experiment: str, salt: str, unit: str) -> float:
    digest = hashlib.sha256(f"{experiment}:{salt}:{unit}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2.0**64


def assign(experiment: str, unit: str) -> str:
    config = EXPERIMENT_CONFIG[experiment]
    b = bucket(experiment, config["salt"], unit)
    cumulative = 0.0
    variants = EXPERIMENTS[experiment]
    for variant, weight in zip(variants, config["weights"], strict=True):
        cumulative += weight
        if b < cumulative:
            return variant
    return variants[-1]


def fixture(n: int = 2000) -> list[dict[str, object]]:
    """Cases both implementations must reproduce exactly (packages/events/test/fixtures)."""
    units = [f"visitor-{i}" for i in range(n // 2)] + [
        f"{i:08x}-0000-4000-8000-{i * 7919:012x}" for i in range(n // 2)
    ]
    return [
        {
            "experiment": exp,
            "unit": u,
            "bucket": bucket(exp, EXPERIMENT_CONFIG[exp]["salt"], u),
            "arm": assign(exp, u),
        }
        for exp in EXPERIMENT_CONFIG
        for u in units
    ]


if __name__ == "__main__":
    import json
    import sys

    json.dump(fixture(), sys.stdout, indent=0)
