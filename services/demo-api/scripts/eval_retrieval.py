"""Measure the retrieval demo's quality on the HotpotQA test suite.

    uv run python services/demo-api/scripts/eval_retrieval.py --artifacts artifacts \
        --out results/retrieval/demo_quality.json

Uses the rag-evaluation-platform project's definitions so the numbers are comparable with the
article: Recall@k averages, per answerable question, the share of its two gold paragraphs found
in the top k (0, 0.5 or 1); both-hops@k counts questions with both gold paragraphs in the top
k. 95% intervals are percentile bootstraps over questions (10,000 resamples). Also reports
how often HNSW returns the same top 10 as exact search, and per-query search latency.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any

import numpy as np
from dga_demo.demos.retrieval import Retrieval, fuse
from dga_demo.embedder import Embedder


def bootstrap(values: np.ndarray[Any, Any], n: int = 10_000, seed: int = 0) -> tuple[float, float]:
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(values), size=(n, len(values)))
    means = values[idx].mean(axis=1)
    lo, hi = np.percentile(means, [2.5, 97.5])
    return float(lo), float(hi)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--artifacts", type=Path, default=Path("artifacts"))
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--k", type=int, default=10)
    args = ap.parse_args()

    root = args.artifacts / "retrieval"
    r = Retrieval(root)
    emb_model = Embedder(args.artifacts / "embedder", threads=4)
    questions = [json.loads(line) for line in (root / "test.jsonl").open()]
    answerable = [q for q in questions if q["answerable"]]
    texts = [q["question"] for q in answerable]
    gold = [set(q["gold_doc_ids"]) for q in answerable]

    t0 = time.perf_counter()
    emb = emb_model.embed_sorted(texts, batch_size=32)
    embed_ms = (time.perf_counter() - t0) * 1000 / len(texts)

    t0 = time.perf_counter()
    d_scores, d_ids = r.dense(emb, r.depth)
    hnsw_ms = (time.perf_counter() - t0) * 1000 / len(texts)
    t0 = time.perf_counter()
    s_ids, s_scores = r.sparse(texts, r.depth)
    bm25_ms = (time.perf_counter() - t0) * 1000 / len(texts)

    vectors = np.load(root / "vectors.npy", mmap_mode="r")
    exact_top = np.argsort(-(emb @ np.asarray(vectors).T), axis=1)[:, : args.k]
    overlap = float(
        np.mean(
            [len(set(exact_top[i]) & set(d_ids[i, : args.k])) / args.k for i in range(len(texts))]
        )
    )

    def score(ranked: list[list[int]]) -> dict[str, Any]:
        recall = np.array(
            [
                len({r.doc_ids[d] for d in top[: args.k]} & g) / len(g)
                for top, g in zip(ranked, gold, strict=True)
            ]
        )
        both = np.array(
            [
                g <= {r.doc_ids[d] for d in top[: args.k]}
                for top, g in zip(ranked, gold, strict=True)
            ],
            dtype=float,
        )
        return {
            f"recall@{args.k}": round(float(recall.mean()), 4),
            f"recall@{args.k}_ci95": [round(x, 4) for x in bootstrap(recall)],
            f"both_hops@{args.k}": round(float(both.mean()), 4),
        }

    hybrid = [
        [h.doc for h in fuse(d_ids[i], d_scores[i], s_ids[i], s_scores[i], r.alpha, args.k)]
        for i in range(len(texts))
    ]
    dense_only = [list(d_ids[i, : args.k]) for i in range(len(texts))]
    bm25_only = [
        [int(x) for x, s in zip(s_ids[i], s_scores[i], strict=True) if s > 0][: args.k]
        for i in range(len(texts))
    ]

    params = json.loads((root / "params.json").read_text())
    result = {
        "suite": "rag-evaluation-platform test split, answerable questions",
        "questions": len(texts),
        "config": {
            "embedder": "bge-small-en-v1.5 (Qdrant ONNX), CLS pooling, 256 tokens",
            "dense_index": params["hnsw"] | {"efSearch": 128},
            "bm25": params["bm25"],
            "fusion": {"method": "weighted min-max", "alpha": r.alpha, "depth": r.depth},
            "reranker": None,
        },
        "pipelines": {
            "hybrid (demo)": score(hybrid),
            "dense": score(dense_only),
            "bm25": score(bm25_only),
        },
        "hnsw_vs_exact_top10_overlap": round(overlap, 4),
        "latency_ms_per_query_batched": {
            "embed": round(embed_ms, 2),
            "hnsw": round(hnsw_ms, 3),
            "bm25": round(bm25_ms, 3),
        },
        "index_build": params["build_seconds"]
        | {"threads": params["threads"], "docs": params["docs"]},
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result["pipelines"], indent=1), "overlap", overlap)


if __name__ == "__main__":
    main()
