"""dga-analytics: sync | report | validate | rct.

dga-analytics sync --dsn postgres://...        (PostHog settings from DGA_POSTHOG_* env)
dga-analytics report --experiment onboarding_v1 --dsn postgres://... --out report.json
dga-analytics validate --out results/experiments/validation.json
dga-analytics rct data/rct/hillstrom.csv --out results/experiments/hillstrom.json
"""

from __future__ import annotations

import argparse
import logging
import os
import sys


def _sync(argv: list[str]) -> int:
    import psycopg

    from dga_analytics.sync import PostHogConfig, PostHogQuery, sync

    ap = argparse.ArgumentParser(prog="dga-analytics sync")
    ap.add_argument("--dsn", default=os.environ.get("DGA_DATABASE_URL"))
    args = ap.parse_args(argv)
    try:
        config = PostHogConfig(
            host=os.environ.get("DGA_POSTHOG_APP_HOST", "https://us.posthog.com"),
            project_id=os.environ["DGA_POSTHOG_PROJECT_ID"],
            api_key=os.environ["DGA_POSTHOG_PERSONAL_API_KEY"],
        )
    except KeyError as exc:
        print(f"missing environment variable {exc}", file=sys.stderr)
        return 2
    with psycopg.connect(args.dsn) as conn:
        result = sync(conn, PostHogQuery(config))
    print(result)
    return 0


def main(argv: list[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    cmd, rest = argv[0], argv[1:]
    if cmd == "sync":
        return _sync(rest)
    if cmd == "report":
        from dga_analytics.report import main as report

        return report(rest)
    if cmd == "validate":
        from dga_analytics.validate import main as validate

        sys.argv = ["validate", *rest]
        validate()
        return 0
    if cmd == "rct":
        from dga_analytics.rct import main as rct

        sys.argv = ["rct", *rest]
        rct()
        return 0
    print(f"unknown command {cmd!r}\n{__doc__}", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
