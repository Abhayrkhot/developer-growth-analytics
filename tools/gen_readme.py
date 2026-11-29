"""Render the README's result sections from files in results/.

    uv run python tools/gen_readme.py          # rewrite README.md in place
    uv run python tools/gen_readme.py --check  # exit 1 if README.md is out of date

Each section lives between `<!-- BEGIN:name -->` and `<!-- END:name -->` markers. A section whose
results file does not exist yet renders as a short "not measured yet" line, never a number.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
README = ROOT / "README.md"
RESULTS = ROOT / "results"


def _load(rel: str) -> dict[str, Any] | None:
    path = RESULTS / rel
    return json.loads(path.read_text()) if path.exists() else None


def _kb(n: int) -> str:
    return f"{n / 1024:.0f} KB"


def lighthouse() -> str:
    data = _load("lighthouse/box-mobile.json")
    if data is None:
        return "_Not measured yet._"
    env = data["environment"]
    t = env["throttling"]
    runs = {p["runs"] for p in data["pages"]}
    rows = [
        "| Page | Performance | Accessibility | Best practices | SEO | LCP | TBT | CLS | JS |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for p in data["pages"]:
        s, m = p["scores_median"], p["representative_run"]
        rows.append(
            f"| `{p['path']}` | {s['performance']} | {s['accessibility']} | "
            f"{s['best-practices']} | {s['seo']} | {m['lcp_ms'] / 1000:.2f} s | "
            f"{m['tbt_ms']:.0f} ms | {m['cls']:.3f} | {_kb(p['transfer_bytes']['script'])} |"
        )
    worst = data["worst_median"]
    lowest = min(worst.values())
    return "\n".join(
        [
            f"Lowest median score on any page and category: **{lowest}**. Worst page per "
            f"category: performance {worst['performance']}, accessibility "
            f"{worst['accessibility']}, best practices {worst['best-practices']}, "
            f"SEO {worst['seo']}.",
            "",
            *rows,
            "",
            f"Lighthouse {env['lighthouse']}, {env['form_factor']} preset, "
            f"{env['throttling_method']} throttling ({t['rttMs']:.0f} ms RTT, "
            f"{t['throughputKbps'] / 1024:.1f} Mbps, {t['cpuSlowdownMultiplier']:g}x CPU "
            f"slowdown), median of {', '.join(str(r) for r in sorted(runs))} runs per page, "
            f"production build served by `next start` (commit `{data['git_sha']}`). Scores are "
            f"medians; LCP, TBT, CLS and JS (transferred script bytes) are from the median run. "
            f"Source: [`results/lighthouse/box-mobile.json`](results/lighthouse/box-mobile.json).",
        ]
    )


SECTIONS: dict[str, Callable[[], str]] = {"lighthouse": lighthouse}


def render(text: str) -> str:
    for name, fn in SECTIONS.items():
        pattern = re.compile(rf"(<!-- BEGIN:{name} -->\n).*?(<!-- END:{name} -->)", re.S)
        match = pattern.search(text)
        if match is None:
            raise SystemExit(f"README.md has no {name} section markers")
        text = text[: match.end(1)] + fn().rstrip("\n") + "\n" + text[match.start(2) :]
    return text


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true")
    args = ap.parse_args(argv)
    current = README.read_text()
    rendered = render(current)
    if args.check:
        if rendered != current:
            print("README.md is out of date: run tools/gen_readme.py", file=sys.stderr)
            return 1
        return 0
    README.write_text(rendered)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
