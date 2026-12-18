import time

import numpy as np

from core.physics.assimilation import effective_sample_size, importance_weights, systematic_resample
from core.physics.dbm import AU_KM, DEFAULT_R0_KM, arrival_time_s, position_km, run_ensemble, speed_kms


def _integrate(v0, w, gamma, r0, t_end, dt=20.0):
    """Independent RK4 integration of dv/dt = -gamma (v-w)|v-w|, dr/dt = v."""
    def f(v):
        return -gamma * (v - w) * abs(v - w)
    r, v, t = r0, v0, 0.0
    while t < t_end:
        h = min(dt, t_end - t)
        k1 = f(v); k2 = f(v + 0.5 * h * k1); k3 = f(v + 0.5 * h * k2); k4 = f(v + h * k3)
        v_new = v + h * (k1 + 2 * k2 + 2 * k3 + k4) / 6
        r += h * 0.5 * (v + v_new)  # trapezoid on r is fine at this dt
        v, t = v_new, t + h
    return r, v


def test_closed_form_matches_numerical_integration():
    for v0, w, gamma in [(1200, 400, 0.2e-7), (500, 450, 0.5e-7), (350, 450, 0.3e-7)]:
        t_end = 60 * 3600.0
        r_num, v_num = _integrate(v0, w, gamma, DEFAULT_R0_KM, t_end)
        assert abs(float(position_km(t_end, v0, w, gamma)) - r_num) / r_num < 1e-4
        assert abs(float(speed_kms(t_end, v0, w, gamma)) - v_num) < 0.5


def test_arrival_inverts_position():
    v0 = np.array([600.0, 1000.0, 2000.0, 300.0]); w = np.full(4, 400.0); g = np.full(4, 0.2e-7)
    t = arrival_time_s(v0, w, g, AU_KM)
    assert np.allclose(position_km(t, v0, w, g), AU_KM, rtol=1e-9)
    assert np.all(np.diff(t[:3]) < 0)  # faster CME arrives sooner


def test_arrival_zero_if_already_past():
    assert float(arrival_time_s(800, 400, 0.2e-7, 1.0e6)) == 0.0


def test_ensemble_is_reproducible_and_fast():
    a = run_ensemble(1000, AU_KM, n=5000, seed=42)
    b = run_ensemble(1000, AU_KM, n=5000, seed=42)
    assert np.array_equal(a["arrival_hours"], b["arrival_hours"])
    t0 = time.perf_counter()
    run_ensemble(1000, AU_KM, n=5000, seed=1)
    elapsed = time.perf_counter() - t0
    assert elapsed < 0.5, f"5000-member ensemble took {elapsed:.3f}s (target < 0.3s)"
    assert 20 < np.median(a["arrival_hours"]) < 120  # sanity: ~1000 km/s CME reaches 1 AU in a day or two


def test_assimilation_tightens_spread():
    ens = run_ensemble(1000, AU_KM, n=5000, seed=3)
    t = ens["arrival_hours"]
    obs = float(np.median(t))
    w = importance_weights(t, obs, sigma_h=1.0)
    assert abs(w.sum() - 1.0) < 1e-12
    assert 1.0 < effective_sample_size(w) < len(t)
    idx = systematic_resample(w, seed=0)
    assert np.std(t[idx]) < np.std(t)
    assert np.array_equal(idx, systematic_resample(w, seed=0))  # deterministic
