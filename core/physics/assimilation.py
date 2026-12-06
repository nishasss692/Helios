"""Bayesian importance reweighting and regularized resampling for shock observations. OWNER: Person A.

Weights: w_i ∝ exp(-(t_i - t_obs)^2 / (2 sigma^2)). Resample when ESS drops below a threshold,
followed by small Gaussian kernel jitter on (v0, w, log gamma) so resampled members remain distinct.
If ESS collapses below ``min_ess``, falls back to uniform prior weights and flags ``ess_collapsed=True``.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np


def importance_weights(predicted_arrival_h, observed_arrival_h: float, sigma_h: float):
    d = (np.asarray(predicted_arrival_h, dtype=float) - observed_arrival_h) / sigma_h
    logw = -0.5 * d * d
    logw -= logw.max()  # numerical stability
    w = np.exp(logw)
    return w / w.sum()


def effective_sample_size(weights) -> float:
    w = np.asarray(weights, dtype=float)
    denom = float(np.sum(w * w))
    if denom <= 0.0 or not np.isfinite(denom):
        return 0.0
    return float(1.0 / denom)


def systematic_resample(weights, seed: int) -> np.ndarray:
    """Returns indices of resampled members (deterministic given seed)."""
    w = np.asarray(weights, dtype=float)
    n = len(w)
    rng = np.random.default_rng(seed)
    positions = (rng.random() + np.arange(n)) / n
    cumsum = np.cumsum(w)
    cumsum[-1] = 1.0
    return np.searchsorted(cumsum, positions)


def regularize_parameters(
    v0: np.ndarray,
    w: np.ndarray,
    gamma: np.ndarray,
    seed: int,
    jitter_frac: float = 0.05,
    w_min: float = 250.0,
    w_max: float = 700.0,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Add small deterministic kernel jitter to resampled (v0, w, gamma) so duplicates differ."""
    if jitter_frac <= 0.0:
        return v0.copy(), w.copy(), gamma.copy()
    n = len(v0)
    rng = np.random.default_rng(seed)
    sigma_v0 = jitter_frac * max(float(np.std(v0)), 1e-6)
    sigma_w = jitter_frac * max(float(np.std(w)), 1e-6)
    log_g = np.log(gamma)
    sigma_lg = jitter_frac * max(float(np.std(log_g)), 1e-6)

    v0_j = np.clip(v0 + rng.normal(0.0, sigma_v0, n), 100.0, None)
    w_j = np.clip(w + rng.normal(0.0, sigma_w, n), w_min, w_max)
    gamma_j = np.exp(log_g + rng.normal(0.0, sigma_lg, n))
    return v0_j, w_j, gamma_j


def count_unique_members(v0: np.ndarray, w: np.ndarray, gamma: np.ndarray) -> int:
    return len(set(zip(v0.tolist(), w.tolist(), gamma.tolist(), strict=True)))


@dataclass(frozen=True)
class AssimilationOutcome:
    weights: np.ndarray
    ess: float
    ess_before: float
    ess_after: float
    n_unique_before_jitter: int
    resampled_indices: np.ndarray | None
    ess_collapsed: bool


def reweight_and_resample(
    predicted_arrival_h: np.ndarray,
    observed_arrival_h: float,
    sigma_h: float,
    seed: int,
    min_ess: float = 25.0,
    resample_ratio: float = 0.5,
) -> AssimilationOutcome:
    """Compute importance weights, check ESS collapse, and systematically resample if needed."""
    w = importance_weights(predicted_arrival_h, observed_arrival_h, sigma_h)
    ess_before = effective_sample_size(w)
    n = len(w)
    if not np.isfinite(ess_before) or ess_before < min_ess:
        return AssimilationOutcome(
            weights=np.full(n, 1.0 / n, dtype=float),
            ess=ess_before,
            ess_before=ess_before,
            ess_after=float(n),
            n_unique_before_jitter=n,
            resampled_indices=None,
            ess_collapsed=True,
        )
    idx = systematic_resample(w, seed=seed) if ess_before < resample_ratio * n else None
    ess_after = float(n) if idx is not None else ess_before
    n_unique_before = int(len(np.unique(idx))) if idx is not None else n
    return AssimilationOutcome(
        weights=w,
        ess=ess_before,
        ess_before=ess_before,
        ess_after=ess_after,
        n_unique_before_jitter=n_unique_before,
        resampled_indices=idx,
        ess_collapsed=False,
    )
