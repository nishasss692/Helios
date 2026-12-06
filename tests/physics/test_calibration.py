from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from core.benchmarks.calibration import (
    CalibrationEvent,
    apply_spread_inflation,
    bootstrap_ci,
    brier_skill_score,
    crps_empirical,
    evaluate_enlil_baseline,
    evaluate_ensemble,
    load_priors_config,
    pit_histogram,
    reliability_diagram,
)
from core.ingestion.normalize import CMEAnalysis
from core.physics.dbm import AU_KM
from core.physics.ensemble import EnsembleConfig


def test_crps_empirical_and_point():
    # Degenerate single sample -> |x - obs|
    assert crps_empirical(np.array([10.0]), 13.5) == 3.5
    # Exact match -> 0
    assert crps_empirical(np.array([10.0, 10.0, 10.0]), 10.0) == 0.0
    # Narrower well-centered ensemble beats biased ensemble
    good = np.linspace(48.0, 52.0, 101)
    bad = np.linspace(60.0, 70.0, 101)
    assert crps_empirical(good, 50.0) < crps_empirical(bad, 50.0)


def test_pit_histogram_and_bootstrap_ci():
    pits = [0.05, 0.15, 0.55, 0.95, 1.0]
    hist = pit_histogram(pits, bins=10)
    assert sum(hist) == 5
    assert hist[0] == 1 and hist[1] == 1 and hist[5] == 1 and hist[9] == 2

    est, lo, hi = bootstrap_ci([1.0, 2.0, 3.0, 4.0, 5.0], np.mean, seed=0, n_boot=200)
    assert lo <= est <= hi


def test_evaluate_ensemble_and_enlil_on_synthetic_events():
    t_ref = datetime(2023, 6, 1, 0, 0, tzinfo=timezone.utc)
    t_sub = datetime(2023, 6, 1, 4, 0, tzinfo=timezone.utc)
    a = CMEAnalysis(
        associated_cme_id="SYN-1",
        submission_time=t_sub,
        as_of_basis="submission_time",
        time21_5=t_ref,
        speed=800.0,
        latitude=0.0,
        longitude=0.0,
        half_angle=45.0,
    )
    ev1 = CalibrationEvent(
        cme_id="SYN-1",
        year=2023,
        forecast_time=t_sub,
        analysis=a,
        obs_arrival_time=t_ref + timedelta(hours=55.0),
        enlil_arrival_time=t_ref + timedelta(hours=52.0),
        target_distance_km=AU_KM,
        target_lon_deg=0.0,
        target_lat_deg=0.0,
    )
    ev2 = CalibrationEvent(
        cme_id="SYN-2",
        year=2023,
        forecast_time=t_sub,
        analysis=a,
        obs_arrival_time=t_ref + timedelta(hours=60.0),
        enlil_arrival_time=None,
        target_distance_km=AU_KM,
        target_lon_deg=0.0,
        target_lat_deg=0.0,
    )
    neg = CalibrationEvent(
        cme_id="SYN-NEG",
        year=2023,
        forecast_time=t_sub,
        analysis=a,
        obs_arrival_time=None,
        enlil_arrival_time=t_ref + timedelta(hours=52.0),
        target_distance_km=AU_KM,
        target_lon_deg=120.0,
        target_lat_deg=0.0,
    )
    m = evaluate_ensemble([ev1, ev2], EnsembleConfig(), non_hit_events=[neg], n_members=300, seed=0)
    assert m.n_events == 2
    assert sum(m.pit_counts) == 2
    assert m.brier_score is not None and 0.0 <= m.brier_score[0] <= 1.0

    enlil = evaluate_enlil_baseline([ev1, ev2], seed=0)
    assert enlil.n_events == 1
    assert enlil.n_excluded_no_enlil == 1
    assert enlil.mae_h[0] == 3.0


def test_spread_inflation_brier_and_reliability():
    x = np.array([10.0, 20.0, 30.0])
    scaled = apply_spread_inflation(x, 2.0)
    assert np.allclose(scaled, [0.0, 20.0, 40.0])

    brier, brier_clim, bss = brier_skill_score([0.9, 0.1], [1.0, 0.0])
    assert brier < brier_clim
    assert bss > 0.0

    rel = reliability_diagram([0.1, 0.1, 0.9], [0.0, 1.0, 1.0], n_bins=5)
    assert len(rel) == 5
    assert rel[0]["count"] == 2 and rel[0]["emp_rate"] == 0.5
    assert rel[4]["count"] == 1 and rel[4]["emp_rate"] == 1.0

    v11_path = Path("config/dbm_priors_v1_1.json")
    if v11_path.exists():
        cfg, k = load_priors_config(v11_path)
        assert cfg.config_version == "priors-v1.1"
        assert k > 1.0
