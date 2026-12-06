"""Bayesian importance reweighting for shock observations. OWNER: Person A.

Weights: w_i ∝ exp(-(t_i - t_obs)^2 / (2 sigma^2)). Resample when ESS drops below a threshold.
If ESS collapses below ``min_ess`` (observation is far outside the prior ensemble), falls back
to uniform prior weights and flags ``ess_collapsed=True`` instead of collapsing to 1 particle.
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


@dataclass(frozen=True)
class AssimilationOutcome:
    weights: np.ndarray
    ess: float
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
    ess = effective_sample_size(w)
    n = len(w)
    if not np.isfinite(ess) or ess < min_ess:
        return AssimilationOutcome(
            weights=np.full(n, 1.0 / n, dtype=float),
            ess=ess,
            resampled_indices=None,
            ess_collapsed=True,
        )
    idx = systematic_resample(w, seed=seed) if ess < resample_ratio * n else None
    return AssimilationOutcome(
        weights=w,
        ess=ess,
        resampled_indices=idx,
        ess_collapsed=False,
    )
