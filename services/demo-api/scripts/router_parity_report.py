"""Measure how exactly the demo reproduces the router project, into results/router/parity.json.

    uv run python services/demo-api/scripts/router_parity_report.py --artifacts artifacts \
        --out results/router/parity.json
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import numpy as np
from dga_demo.demos.router import PRESETS, Router
from dga_demo.embedder import Embedder


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", type=Path, default=Path("artifacts"))
    ap.add_argument("--out", type=Path, required=True)
    args = ap.parse_args()
    fx = np.load(args.artifacts / "router" / "parity.npz")
    prompts = json.loads(str(fx["prompts"]))
    emb = Embedder(args.artifacts / "embedder", threads=4).embed(prompts)
    router = Router(args.artifacts / "router")
    chars = np.array([len(p) for p in prompts], dtype=np.int64)
    cos = np.sum(emb * fx["embeddings"], axis=1)
    q = router.quality(emb, chars)
    results = router.run(emb, prompts)
    ours = np.array([[r.choices[n] for n in PRESETS] for r in results])
    agree = {n: float((ours[:, i] == fx["decisions"][:, i]).mean()) for i, n in enumerate(PRESETS)}
    out = {
        "prompts": len(prompts),
        "reference": "model-router-cost-optimizer's own Embedder (fastembed) and load_router",
        "embedding_cosine": {"min": float(cos.min()), "mean": float(cos.mean())},
        "quality_max_abs_diff": float(np.abs(q - fx["quality"]).max()),
        "cost_max_rel_diff": float(
            np.max(np.abs(router.cost(chars) - fx["cost"]) / np.abs(fx["cost"]))
        ),
        "decision_agreement": agree,
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
