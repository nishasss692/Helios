"""Bayesian importance reweighting for shock observations. OWNER: Person A.

Weights: w_i ∝ exp(-(t_i - t_obs)^2 / (2 sigma^2)). Resample when ESS drops below a threshold.
TODO(Person A): wire to EnsembleSummary (prior_ref, ess), re-project resampled members to targets.
"""
from __future__ import annotations

import numpy as np


def importance_weights(predicted_arrival_h, observed_arrival_h: float, sigma_h: float):
    d = (np.asarray(predicted_arrival_h, dtype=float) - observed_arrival_h) / sigma_h
    logw = -0.5 * d * d
    logw -= logw.max()  # numerical stability
    w = np.exp(logw)
    return w / w.sum()


def effective_sample_size(weights) -> float:
    w = np.asarray(weights, dtype=float)
    return float(1.0 / np.sum(w * w))


def systematic_resample(weights, seed: int) -> np.ndarray:
    """Returns indices of resampled members (deterministic given seed)."""
    w = np.asarray(weights, dtype=float)
    n = len(w)
    rng = np.random.default_rng(seed)
    positions = (rng.random() + np.arange(n)) / n
    cumsum = np.cumsum(w)
    cumsum[-1] = 1.0
    return np.searchsorted(cumsum, positions)
