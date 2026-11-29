from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pytest
from dga_demo.demos.quantize import Quantizer, QuantParams, fake_quant, qparams, storage_bits

RNG = np.random.default_rng(0)
W = (RNG.standard_normal((64, 256)) * 0.02).astype(np.float32)
W[3, 7] = 0.4  # an outlier, as real weights have


def test_error_is_within_half_a_step() -> None:
    for bits in (2, 3, 4, 8):
        for sym in (True, False):
            p = QuantParams("m", bits, "group", 32, sym)
            wg = W.reshape(64, 8, 32)
            scale, _ = qparams(wg, bits, sym)
            err = np.abs(fake_quant(W, p) - W).reshape(64, 8, 32)
            assert np.all(err <= scale[..., None] / 2 + 1e-7), (bits, sym)


def test_conventions_match_qlab() -> None:
    wg = W.reshape(64, 8, 32)
    scale, zero = qparams(wg, 4, True)
    np.testing.assert_allclose(scale, np.abs(wg).max(-1) / 7.5, rtol=1e-6)
    assert np.all(zero == 8)
    scale, zero = qparams(wg, 4, False)
    lo, hi = np.minimum(wg.min(-1), 0), np.maximum(wg.max(-1), 0)
    np.testing.assert_allclose(scale, (hi - lo) / 15, rtol=1e-6)
    assert np.all((zero >= 0) & (zero <= 15)) and np.all(zero == np.round(zero))
    # Zero is exactly representable in asymmetric mode.
    w0 = W.copy()
    w0[:, :32] = 0.0
    assert np.all(fake_quant(w0, QuantParams("m", 4, "group", 32, False))[:, :32] == 0.0)


def test_storage_matches_the_article() -> None:
    shape = (1024, 3072)
    asym = storage_bits(shape, QuantParams("m", 4, "group", 128, False)) / (1024 * 3072)
    sym = storage_bits(shape, QuantParams("m", 4, "group", 128, True)) / (1024 * 3072)
    assert sym == pytest.approx(4.125)
    assert asym == pytest.approx(4.15625)


def test_more_bits_and_smaller_groups_reduce_error(tmp_path: Path) -> None:
    np.save(tmp_path / "w.npy", W)
    (tmp_path / "matrices.json").write_text(
        json.dumps(
            {
                "source": "test",
                "matrices": {"m": {"file": "w.npy", "shape": [64, 256], "description": "test"}},
            }
        )
    )
    q = Quantizer(tmp_path)
    err = {
        (b, g): q.run_one(QuantParams("m", b, "group", g, False)).rel_error
        for b in (2, 3, 4, 8)
        for g in (32, 128)
    }
    assert err[(2, 32)] > err[(3, 32)] > err[(4, 32)] > err[(8, 32)]
    assert err[(4, 32)] < err[(4, 128)]
    per_tensor = q.run_one(QuantParams("m", 4, "tensor", None, False))
    assert per_tensor.rel_error > err[(4, 128)]  # the outlier stretches one global scale
    out = per_tensor.to_json()
    assert sum(out["error_hist"]) == pytest.approx(1.0, abs=1e-3)
    assert out["sqnr_db"] > 0


@pytest.mark.parametrize(
    "params",
    [
        QuantParams("nope", 4, "group", 128, False),
        QuantParams("m", 5, "group", 128, False),
        QuantParams("m", 4, "group", 100, False),
        QuantParams("m", 4, "channel", 128, False),
    ],
)
def test_invalid_params(params: QuantParams) -> None:
    with pytest.raises(ValueError):
        params.validate({"m": W})
