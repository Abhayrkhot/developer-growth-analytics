"""Hybrid search over the 100K-paragraph HotpotQA Wikipedia corpus on a CPU budget.

Dense: bge-small-en-v1.5 (the same embedder as the router) over `title\\ntext`, HNSW index.
Sparse: BM25 (bm25s, Lucene variant, k1 0.9, b 0.4, Snowball stemming, English stopwords),
the settings the rag-evaluation-platform project selected. Fusion: alpha * dense + (1 - alpha) *
BM25 on min-max normalised scores over the top 100 of each list (alpha 0.7, the project's
selected weight). No cross-encoder reranker: that is the part that does not fit the CPU budget.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, cast

import bm25s
import faiss
import numpy as np
import numpy.typing as npt
import Stemmer
from bm25s.tokenization import Tokenizer

F32 = npt.NDArray[np.float32]

SNIPPET_CHARS = 280


@dataclass(frozen=True, slots=True)
class Hit:
    doc: int
    score: float
    dense_rank: int | None
    bm25_rank: int | None


@dataclass(frozen=True, slots=True)
class RetrievalResult:
    hits: tuple[Hit, ...]
    dense_ms: float
    bm25_ms: float

    def to_json(self, corpus: Retrieval) -> dict[str, Any]:
        return {
            "hits": [
                {
                    "doc_id": corpus.doc_ids[h.doc],
                    "title": corpus.titles[h.doc],
                    "snippet": corpus.snippet(h.doc),
                    "score": round(h.score, 4),
                    "dense_rank": h.dense_rank,
                    "bm25_rank": h.bm25_rank,
                    "found_by": (
                        "both"
                        if h.dense_rank and h.bm25_rank
                        else "dense"
                        if h.dense_rank
                        else "bm25"
                    ),
                }
                for h in self.hits
            ],
            "timing_ms": {"dense": round(self.dense_ms, 2), "bm25": round(self.bm25_ms, 2)},
        }


def _minmax(scores: npt.NDArray[np.float32]) -> npt.NDArray[np.float32]:
    if scores.size == 0:
        return scores
    lo, hi = float(scores.min()), float(scores.max())
    if hi - lo <= 0:
        return np.ones_like(scores)
    out: npt.NDArray[np.float32] = (scores - lo) / (hi - lo)
    return out


def fuse(
    dense_ids: npt.NDArray[np.int64],
    dense_scores: npt.NDArray[np.float32],
    bm25_ids: npt.NDArray[np.int64],
    bm25_scores: npt.NDArray[np.float32],
    alpha: float,
    k: int,
) -> list[Hit]:
    """Weighted fusion of min-max normalised scores; a document missing from a list scores 0.

    Ties break on document index so results are deterministic.
    """
    keep_d = dense_ids >= 0
    keep_s = bm25_scores > 0
    d_ids, d_norm = dense_ids[keep_d], _minmax(dense_scores[keep_d])
    s_ids, s_norm = bm25_ids[keep_s], _minmax(bm25_scores[keep_s])
    d_rank = {int(i): r for r, i in enumerate(d_ids, start=1)}
    s_rank = {int(i): r for r, i in enumerate(s_ids, start=1)}
    d_map = dict(zip(d_ids.tolist(), d_norm.tolist(), strict=True))
    s_map = dict(zip(s_ids.tolist(), s_norm.tolist(), strict=True))
    scored = {
        doc: alpha * d_map.get(doc, 0.0) + (1 - alpha) * s_map.get(doc, 0.0)
        for doc in set(d_map) | set(s_map)
    }
    top = sorted(scored.items(), key=lambda kv: (-kv[1], kv[0]))[:k]
    return [Hit(doc, score, d_rank.get(doc), s_rank.get(doc)) for doc, score in top]


class Retrieval:
    def __init__(self, directory: Path, *, ef_search: int = 128) -> None:
        params = json.loads((directory / "params.json").read_text())
        self.alpha = float(params["alpha"])
        self.depth = int(params["depth"])
        self.doc_ids: list[str] = []
        self.titles: list[str] = []
        self.texts: list[str] = []
        with (directory / "docs.jsonl").open() as f:
            for line in f:
                d = json.loads(line)
                self.doc_ids.append(d["doc_id"])
                self.titles.append(d["title"])
                self.texts.append(d["text"])
        self.index = faiss.read_index(str(directory / "dense.faiss"))
        cast(Any, self.index).hnsw.efSearch = ef_search
        self.bm25 = bm25s.BM25.load(str(directory / "bm25s"), mmap=True)
        self.tokenizer = Tokenizer(stemmer=Stemmer.Stemmer("english"), stopwords="en")
        self.tokenizer.load_vocab(str(directory / "bm25s"))
        self.tokenizer.load_stopwords(str(directory / "bm25s"))
        if self.index.ntotal != len(self.doc_ids):
            raise ValueError("dense index and document list differ in size")

    def snippet(self, doc: int) -> str:
        text = self.texts[doc]
        if len(text) <= SNIPPET_CHARS:
            return text
        cut = text.rfind(" ", 0, SNIPPET_CHARS)
        return text[: cut if cut > 0 else SNIPPET_CHARS] + "..."

    def dense(self, emb: F32, depth: int) -> tuple[npt.NDArray[np.float32], npt.NDArray[np.int64]]:
        scores, ids = self.index.search(np.ascontiguousarray(emb, dtype=np.float32), depth)
        return scores, ids

    def sparse(
        self, queries: list[str], depth: int
    ) -> tuple[npt.NDArray[np.int64], npt.NDArray[np.float32]]:
        tokens = self.tokenizer.tokenize(
            queries, update_vocab=False, return_as="tuple", show_progress=False
        )
        ids, scores = self.bm25.retrieve(
            tokens, k=min(depth, len(self.doc_ids)), show_progress=False, n_threads=1
        )
        return np.asarray(ids, dtype=np.int64), np.asarray(scores, dtype=np.float32)

    def run(self, emb: F32, queries: list[str], k: int = 10) -> list[RetrievalResult]:
        t0 = time.perf_counter()
        d_scores, d_ids = self.dense(emb, self.depth)
        t1 = time.perf_counter()
        s_ids, s_scores = self.sparse(queries, self.depth)
        t2 = time.perf_counter()
        n = len(queries)
        dense_ms, bm25_ms = (t1 - t0) * 1000 / n, (t2 - t1) * 1000 / n
        return [
            RetrievalResult(
                tuple(fuse(d_ids[i], d_scores[i], s_ids[i], s_scores[i], self.alpha, k)),
                dense_ms,
                bm25_ms,
            )
            for i in range(n)
        ]
