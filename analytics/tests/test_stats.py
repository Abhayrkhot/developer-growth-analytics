from __future__ import annotations

import itertools
import math

import numpy as np
import pytest
from dga_analytics.stats import (
    SequentialTest,
    difference,
    regression_adjusted,
    sample_size_per_arm,
    srm_test,
)


def test_srm() -> None:
    assert not srm_test((5000, 5000), (0.5, 0.5)).mismatch
    assert srm_test((5100, 4900), (0.5, 0.5)).p_value == pytest.approx(0.0455, abs=1e-3)
    assert srm_test((5300, 4700), (0.5, 0.5)).mismatch
    assert not srm_test((7000, 3000), (0.7, 0.3)).mismatch


def test_difference_matches_the_textbook_interval() -> None:
    y_c = np.r_[np.ones(100), np.zeros(900)]
    y_t = np.r_[np.ones(150), np.zeros(850)]
    est = difference(y_c, y_t)
    se = math.sqrt(0.1 * 0.9 * 1000 / 999 / 1000 + 0.15 * 0.85 * 1000 / 999 / 1000)
    assert est.diff == pytest.approx(0.05)
    assert est.se == pytest.approx(se)
    assert est.ci == pytest.approx((0.05 - 1.959964 * se, 0.05 + 1.959964 * se), rel=1e-5)
    assert est.rel_lift == pytest.approx(0.5)
    assert est.rel_ci[0] < 0.5 < est.rel_ci[1]
    assert est.p_value < 0.01


def test_regression_adjustment_is_unbiased_and_tighter_with_a_predictive_covariate() -> None:
    rng = np.random.default_rng(1)
    n = 20000
    x = rng.integers(0, 2, size=n).astype(float)  # a covariate that moves the base rate a lot
    t = rng.random(n) < 0.5
    y = (rng.random(n) < 0.1 + 0.4 * x + 0.05 * t).astype(float)
    res = regression_adjusted(y, t, x[:, None])
    assert res.ci[0] < 0.05 < res.ci[1]
    assert res.se < res.unadjusted_se
    # The covariate explains about 18% of the outcome variance (0.4^2 * 0.25 / 0.22).
    assert 0.12 < res.variance_reduction < 0.25
    noise = rng.random((n, 1))
    plain = regression_adjusted(y, t, noise)
    assert abs(plain.variance_reduction) < 0.01  # an unrelated covariate changes nothing


def test_sequential_test_rejects_real_effects_and_bounds_the_truth() -> None:
    rng = np.random.default_rng(2)
    test = SequentialTest(tau2=0.06**2)
    y_c, y_t = rng.random(6000) < 0.24, rng.random(6000) < 0.34
    for k in range(200, 6001, 200):
        a, b = y_c[:k], y_t[:k]
        look = test.update(a.sum(), a.sum(), k, b.sum(), b.sum(), k)
    assert test.rejected
    assert look.cs[0] < 0.10 < look.cs[1]
    assert look.cs[0] > 0
    # p-values never go back up: they are a running minimum.
    ps = [lk.p_value for lk in test.looks]
    assert all(b <= a for a, b in itertools.pairwise(ps))


def test_sample_size() -> None:
    assert sample_size_per_arm(0.24, 0.36) == 228
    assert sample_size_per_arm(0.24, 0.30) > sample_size_per_arm(0.24, 0.36)
