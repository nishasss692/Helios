"""Drag-Based Model (DBM) for CME propagation. OWNER: Person A.

dv/dt = -gamma * (v - w) * |v - w|

Closed form (s = sign(v0 - w), D = |v0 - w|):
    v(t) = (v0 - w) / (1 + gamma*D*t) + w
    r(t) = (s/gamma) * ln(1 + gamma*D*t) + w*t + r0

Units: km, s, km/s, gamma in 1/km. Typical gamma ~ 0.1e-7 .. 2e-7 1/km; w ~ 300-600 km/s.
Default start distance r0 = 21.5 solar radii (matching DONKI's ``time21_5`` reference height),
configurable via ``r0`` / ``r0_km``.
Arrival time has no closed-form inverse, so we solve r(t) = D_target with a vectorised bisection
(r(t) is strictly increasing, and v(t) >= min(v0, w) gives a guaranteed upper bracket).
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

AU_KM = 149_597_870.7
R_SUN_KM = 695_700.0
DEFAULT_R0_RS = 21.5
DEFAULT_R0_KM = DEFAULT_R0_RS * R_SUN_KM


def position_km(t_s, v0, w, gamma, r0=DEFAULT_R0_KM):
    t, v0, w, gamma, r0 = (np.asarray(x, dtype=float) for x in (t_s, v0, w, gamma, r0))
    delta = v0 - w
    s = np.where(delta >= 0, 1.0, -1.0)
    return (s / gamma) * np.log1p(gamma * np.abs(delta) * t) + w * t + r0


def speed_kms(t_s, v0, w, gamma):
    t, v0, w, gamma = (np.asarray(x, dtype=float) for x in (t_s, v0, w, gamma))
    delta = v0 - w
    return delta / (1.0 + gamma * np.abs(delta) * t) + w


def arrival_time_s(v0, w, gamma, distance_km, r0=DEFAULT_R0_KM, iters: int = 60):
    """Seconds after the r0 reference time at which the CME front reaches distance_km."""
    v0, w, gamma, r0, dist = np.broadcast_arrays(
        *(np.asarray(x, dtype=float) for x in (v0, w, gamma, r0, distance_km))
    )
    if np.any(v0 <= 0) or np.any(w <= 0) or np.any(gamma <= 0):
        raise ValueError("v0, w and gamma must be positive")
    lo = np.zeros_like(v0)
    hi = np.maximum(dist - r0, 0.0) / np.minimum(v0, w) * 1.0001 + 1.0
    for _ in range(iters):
        mid = 0.5 * (lo + hi)
        below = position_km(mid, v0, w, gamma, r0) < dist
        lo = np.where(below, mid, lo)
        hi = np.where(below, hi, mid)
    t = 0.5 * (lo + hi)
    return np.where(dist <= r0, 0.0, t)


@dataclass(frozen=True)
class Priors:
    """DEFAULT priors are heuristic assumptions (see docs/ASSUMPTIONS.md). Calibrate later."""

    v0_rel_sigma: float = 0.10  # 10% uncertainty on DONKI speed
    gamma_low: float = 0.1e-7
    gamma_high: float = 2.0e-7  # log-uniform between low and high
    w_mean: float = 400.0
    w_sigma: float = 50.0
    w_min: float = 250.0
    w_max: float = 700.0


def sample_members(v0_nominal_kms: float, n: int, seed: int, priors: Priors = Priors()):
    rng = np.random.default_rng(seed)
    v0 = np.clip(rng.normal(v0_nominal_kms, priors.v0_rel_sigma * v0_nominal_kms, n), 100.0, None)
    gamma = np.exp(rng.uniform(np.log(priors.gamma_low), np.log(priors.gamma_high), n))
    w = np.clip(rng.normal(priors.w_mean, priors.w_sigma, n), priors.w_min, priors.w_max)
    return v0, w, gamma


def run_ensemble(v0_nominal_kms: float, target_distance_km: float, n: int = 5000, seed: int = 0,
                 priors: Priors = Priors(), r0_km: float = DEFAULT_R0_KM) -> dict:
    """Returns arrival-time (hours after reference) and arrival-speed samples.

    TODO(Person A): hit/flank/miss classification from direction + half-angle, quantile
    packaging into core.contracts.EnsembleSummary, .npz persistence with seed.
    """
    v0, w, gamma = sample_members(v0_nominal_kms, n, seed, priors)
    t = arrival_time_s(v0, w, gamma, target_distance_km, r0_km)
    return {
        "arrival_hours": t / 3600.0,
        "arrival_speed_kms": speed_kms(t, v0, w, gamma),
        "v0": v0, "w": w, "gamma": gamma, "seed": seed,
    }
