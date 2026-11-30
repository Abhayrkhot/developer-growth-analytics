"""Statistics for two-arm experiments on a binary (or bounded) metric.

* SRM: chi-square goodness of fit of the arm counts to the planned split.
* Fixed horizon: difference in means with an unpooled normal interval, a two-sided z test, and
  the relative lift with a delta-method interval on the log ratio.
* Regression adjustment (Lin, 2013): OLS of the outcome on treatment, centred pre-exposure
  covariates and their interactions, with HC2 standard errors. It is unbiased under
  randomization and never less precise asymptotically; CUPED is the one-covariate special case.
* Always-valid inference (mixture SPRT, Johari et al. 2017; normal approximation): a p-value and
  a confidence sequence that stay valid however often the experiment is checked, which a
  fixed-horizon test is not.
* Power: sample size per arm for a two-sided two-proportion z test.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
from scipy import stats as sps

F = npt.NDArray[np.float64]


@dataclass(frozen=True)
class SRMResult:
    counts: tuple[int, ...]
    expected_share: tuple[float, ...]
    chi2: float
    p_value: float

    @property
    def mismatch(self) -> bool:
        """Conventional threshold: SRM checks use a strict alpha because they gate everything."""
        return self.p_value < 0.001


def srm_test(counts: tuple[int, ...], weights: tuple[float, ...]) -> SRMResult:
    total = sum(counts)
    expected = [w * total for w in weights]
    chi2 = float(sum((c - e) ** 2 / e for c, e in zip(counts, expected, strict=True)))
    p = float(sps.chi2.sf(chi2, df=len(counts) - 1))
    return SRMResult(tuple(counts), tuple(weights), chi2, p)


@dataclass(frozen=True)
class Estimate:
    control_mean: float
    treatment_mean: float
    n_control: int
    n_treatment: int
    diff: float
    se: float
    ci: tuple[float, float]
    p_value: float
    rel_lift: float
    rel_ci: tuple[float, float]


def difference(y_c: F, y_t: F, alpha: float = 0.05) -> Estimate:
    """Unadjusted difference in means (rates, for 0/1 outcomes) with a Wald interval."""
    n_c, n_t = len(y_c), len(y_t)
    m_c, m_t = float(np.mean(y_c)), float(np.mean(y_t))
    v_c, v_t = float(np.var(y_c, ddof=1)), float(np.var(y_t, ddof=1))
    se = math.sqrt(v_c / n_c + v_t / n_t)
    z = sps.norm.ppf(1 - alpha / 2)
    diff = m_t - m_c
    p = float(2 * sps.norm.sf(abs(diff) / se)) if se > 0 else 1.0
    # Relative lift: delta method on log(m_t / m_c).
    if m_c > 0 and m_t > 0:
        se_log = math.sqrt(v_t / (n_t * m_t**2) + v_c / (n_c * m_c**2))
        log_r = math.log(m_t / m_c)
        rel_ci = (math.exp(log_r - z * se_log) - 1, math.exp(log_r + z * se_log) - 1)
        rel = m_t / m_c - 1
    else:
        rel, rel_ci = float("nan"), (float("nan"), float("nan"))
    return Estimate(m_c, m_t, n_c, n_t, diff, se, (diff - z * se, diff + z * se), p, rel, rel_ci)


@dataclass(frozen=True)
class AdjustedEstimate:
    diff: float
    se: float
    ci: tuple[float, float]
    p_value: float
    unadjusted_se: float

    @property
    def variance_reduction(self) -> float:
        return 1 - (self.se / self.unadjusted_se) ** 2


def regression_adjusted(
    y: F, treated: npt.NDArray[np.bool_], x: F, alpha: float = 0.05
) -> AdjustedEstimate:
    """Lin's estimator: y ~ 1 + t + Xc + t:Xc, Xc centred on the pooled mean, HC2 errors."""
    n = len(y)
    t = treated.astype(np.float64)
    xc = x - x.mean(axis=0)
    design = np.column_stack([np.ones(n), t, xc, t[:, None] * xc])
    # Drop constant covariate columns (for example a channel nobody came from).
    keep = np.concatenate([[True, True], design[:, 2:].std(axis=0) > 0])
    design = design[:, keep]
    xtx_inv = np.linalg.pinv(design.T @ design)
    beta = xtx_inv @ design.T @ y
    resid = y - design @ beta
    leverage = np.einsum("ij,jk,ik->i", design, xtx_inv, design)
    meat = design.T @ (design * (resid**2 / np.clip(1 - leverage, 1e-12, None))[:, None])
    cov = xtx_inv @ meat @ xtx_inv
    diff, se = float(beta[1]), float(math.sqrt(max(cov[1, 1], 0.0)))
    z = sps.norm.ppf(1 - alpha / 2)
    p = float(2 * sps.norm.sf(abs(diff) / se)) if se > 0 else 1.0
    unadj = difference(y[~treated], y[treated], alpha)
    return AdjustedEstimate(diff, se, (diff - z * se, diff + z * se), p, unadj.se)


# ---------------------------------------------------------------------- sequential


@dataclass(frozen=True)
class SequentialLook:
    n_control: int
    n_treatment: int
    diff: float
    p_value: float  # always valid: the running minimum over looks
    cs: tuple[float, float]  # confidence sequence, intersected over looks


def msprt_lambda(diff: float, var: float, tau2: float) -> float:
    """Mixture likelihood ratio for H0: diff = 0, normal mixing prior N(0, tau2)."""
    return math.sqrt(var / (var + tau2)) * math.exp(tau2 * diff**2 / (2 * var * (var + tau2)))


def msprt_halfwidth(var: float, tau2: float, alpha: float) -> float:
    return math.sqrt(
        var * (var + tau2) / tau2 * (math.log((var + tau2) / var) - 2 * math.log(alpha))
    )


class SequentialTest:
    """Always-valid test of a difference in means, updated with cumulative data at each look.

    `tau2` is the mixing variance: it sets the effect size the test is most sensitive to. Using
    the squared minimum detectable effect is a common, reasonable choice.
    """

    def __init__(self, tau2: float, alpha: float = 0.05) -> None:
        self.tau2 = tau2
        self.alpha = alpha
        self.p_value = 1.0
        self.lo, self.hi = -math.inf, math.inf
        self.looks: list[SequentialLook] = []

    def update(
        self, s_c: float, ss_c: float, n_c: int, s_t: float, ss_t: float, n_t: int
    ) -> SequentialLook:
        """Cumulative sums and sums of squares of the outcome in each arm."""
        if min(n_c, n_t) < 2:
            look = SequentialLook(n_c, n_t, float("nan"), self.p_value, (self.lo, self.hi))
            self.looks.append(look)
            return look
        m_c, m_t = s_c / n_c, s_t / n_t
        v_c = max(ss_c / n_c - m_c**2, 1e-12) * n_c / (n_c - 1)
        v_t = max(ss_t / n_t - m_t**2, 1e-12) * n_t / (n_t - 1)
        var = v_c / n_c + v_t / n_t
        diff = m_t - m_c
        lam = msprt_lambda(diff, var, self.tau2)
        self.p_value = min(self.p_value, 1.0 / lam if lam > 0 else 1.0)
        hw = msprt_halfwidth(var, self.tau2, self.alpha)
        self.lo, self.hi = max(self.lo, diff - hw), min(self.hi, diff + hw)
        look = SequentialLook(n_c, n_t, diff, min(self.p_value, 1.0), (self.lo, self.hi))
        self.looks.append(look)
        return look

    @property
    def rejected(self) -> bool:
        return self.p_value < self.alpha


# ---------------------------------------------------------------------- power


def sample_size_per_arm(
    p_control: float, p_treatment: float, alpha: float = 0.05, power: float = 0.8
) -> int:
    """Two-sided two-proportion z test, equal allocation."""
    z_a, z_b = sps.norm.ppf(1 - alpha / 2), sps.norm.ppf(power)
    p_bar = (p_control + p_treatment) / 2
    num = (
        z_a * math.sqrt(2 * p_bar * (1 - p_bar))
        + z_b * math.sqrt(p_control * (1 - p_control) + p_treatment * (1 - p_treatment))
    ) ** 2
    return math.ceil(float(num) / (p_treatment - p_control) ** 2)
