from __future__ import annotations

import json
from pathlib import Path

import numpy as np
from dga_demo.demos.router import PRESETS, Router
from dga_demo.embedder import Embedder


def _write_router(path: Path, n: int = 50, d: int = 8, m: int = 3) -> None:
    rng = np.random.default_rng(1)
    bank = rng.standard_normal((n, d)).astype(np.float32)
    bank /= np.linalg.norm(bank, axis=1, keepdims=True)
    models = ["gpt-4-1106-preview", "cheap-a", "cheap-b"][:m]
    spec = {
        "kind": "ensemble",
        "models": models,
        "config": {
            "members": [
                {"kind": "knn", "config": {"k": 5, "alpha": 1.0}},
                {"kind": "mlp", "config": {"hidden": 4}},
            ]
        },
        "cost_model": {
            "models": models,
            "coef": [[1e-3, 1e-5, 2e-5], [1e-6, 1e-8, 1e-8]],
            "floor": [1e-4, 1e-6, 1e-6],
        },
    }
    (path / "router.json").write_text(json.dumps(spec))
    np.savez(
        path / "arrays.npz",
        **{
            "0__bank": bank,
            "0__labels": rng.random((n, m)),
            "0__prior": rng.random(m),
            "1__0_weight": rng.standard_normal((4, d + 1)).astype(np.float32),
            "1__0_bias": np.zeros(4, np.float32),
            "1__3_weight": rng.standard_normal((m, 4)).astype(np.float32),
            "1__3_bias": np.zeros(m, np.float32),
        },
    )


def test_knn_matches_brute_force(tmp_path: Path) -> None:
    _write_router(tmp_path)
    r = Router(tmp_path)
    emb = r.bank[:2] * 0.9 + 0.1 * r.bank[2:4]
    got = r.knn(emb)
    for i in range(2):
        sims = r.bank @ emb[i]
        top = np.argsort(-sims)[:5]
        w = np.clip(sims[top], 0, None)
        want = (w @ r.labels[top] + r.alpha * r.prior) / (w.sum() + r.alpha)
        np.testing.assert_allclose(got[i], want, rtol=1e-6)


def test_lambda_trades_quality_for_cost(tmp_path: Path) -> None:
    _write_router(tmp_path)
    r = Router(tmp_path)
    emb = r.bank[:20]
    (res,) = r.run(emb[:1], ["a prompt"])
    out = res.to_json()
    assert set(out["choices"]) == set(PRESETS)
    q = np.array(res.quality)
    assert res.choices["best"] == int(np.argmax(q))
    assert res.choices["cheapest"] == int(np.argmin(np.array(res.cost_usd)))
    assert out["choices"]["best"]["cost_vs_reference"] > 0


def test_parity_with_the_router_project(artifacts_dir: Path) -> None:
    """The demo's embedder and NumPy router reproduce the router project's own outputs."""
    fx = np.load(artifacts_dir / "router" / "parity.npz")
    prompts = json.loads(str(fx["prompts"]))
    emb = Embedder(artifacts_dir / "embedder", threads=4).embed(prompts)
    cos = np.sum(emb * fx["embeddings"], axis=1)
    assert cos.min() > 0.9999, f"min cosine {cos.min()}"

    router = Router(artifacts_dir / "router")
    chars = np.array([len(p) for p in prompts], dtype=np.int64)
    q = router.quality(emb, chars)
    np.testing.assert_allclose(q, fx["quality"], atol=2e-4)
    np.testing.assert_allclose(router.cost(chars), fx["cost"], rtol=1e-12)
    # Decisions from the project's own embeddings must match exactly; from ours, all but a
    # near-tie may differ.
    q_ref_emb = router.quality(fx["embeddings"].astype(np.float32), chars)
    np.testing.assert_allclose(q_ref_emb, fx["quality"], atol=1e-6)
    results = router.run(emb, prompts)
    ours = np.array([[r.choices[name] for name in PRESETS] for r in results])
    agree = (ours == fx["decisions"]).mean()
    assert agree >= 0.995, f"decision agreement {agree:.4f}"
