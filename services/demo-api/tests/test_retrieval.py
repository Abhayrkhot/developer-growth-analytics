from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from dga_demo.demos.retrieval import Retrieval, fuse
from dga_demo.embedder import Embedder


def test_fuse_normalises_and_scores_missing_as_zero() -> None:
    dense_ids = np.array([1, 2, 3], dtype=np.int64)
    dense_scores = np.array([0.9, 0.5, 0.1], dtype=np.float32)
    bm25_ids = np.array([3, 4, 9], dtype=np.int64)
    bm25_scores = np.array([12.0, 6.0, 0.0], dtype=np.float32)  # 0 means "no match"
    hits = fuse(dense_ids, dense_scores, bm25_ids, bm25_scores, alpha=0.7, k=10)
    scores = {h.doc: h.score for h in hits}
    assert scores[1] == pytest.approx(0.7)  # top dense, absent from BM25
    assert scores[3] == pytest.approx(0.3)  # bottom dense (0), top BM25 (1)
    assert scores[4] == pytest.approx(0.0)
    assert 9 not in scores  # zero BM25 score is not a hit
    assert [h.doc for h in hits][:2] == [1, 2]
    by_doc = {h.doc: h for h in hits}
    assert by_doc[3].dense_rank == 3 and by_doc[3].bm25_rank == 1
    assert by_doc[1].bm25_rank is None


def test_fuse_breaks_ties_deterministically() -> None:
    ids = np.array([5, 2], dtype=np.int64)
    same = np.array([1.0, 1.0], dtype=np.float32)
    hits = fuse(ids, same, ids, same, alpha=0.5, k=2)
    assert [h.doc for h in hits] == [2, 5]


def test_real_index_finds_gold_paragraphs(artifacts_dir: Path) -> None:
    root = artifacts_dir / "retrieval"
    r = Retrieval(root)
    emb = Embedder(artifacts_dir / "embedder", threads=4)
    questions = [json.loads(line) for line in (root / "test.jsonl").open()]
    answerable = [q for q in questions if q["answerable"]][:40]
    texts = [q["question"] for q in answerable]
    results = r.run(emb.embed(texts), texts)
    found = 0
    for q, res in zip(answerable, results, strict=True):
        top = {r.doc_ids[h.doc] for h in res.hits}
        found += bool(top & set(q["gold_doc_ids"]))
    assert found / len(answerable) > 0.8
    payload = results[0].to_json(r)
    assert len(payload["hits"]) == 10
    assert {"title", "snippet", "found_by"} <= set(payload["hits"][0])
