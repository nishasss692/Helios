import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
import pytest

from core.ingestion.normalize import IPS, CMEAnalysis, NormalizedDataset
from core.physics.dbm import DEFAULT_R0_KM
from core.physics.ensemble import (
    EnsembleConfig,
    ObserverTrack,
    assimilate_shock,
    dedupe_analyses,
    run_cme_ensemble,
    solve_target_arrival_geometry,
)
from core.physics.geometry import DEFAULT_EPHEMERIS_DIR, DEFAULT_EPHEMERIS_FILE

HAS_DE440S = (DEFAULT_EPHEMERIS_DIR / DEFAULT_EPHEMERIS_FILE).exists()
SKIP_REASON = f"{DEFAULT_EPHEMERIS_FILE} not found in {DEFAULT_EPHEMERIS_DIR}"
DAY1_FIXTURE = Path("data/snapshots/day1/day1_fixture.json")
STEREOA_FIXTURE = Path("tests/physics/fixtures/stereoa_2022_2024.json")


def test_dedupe_analyses_respects_as_of_and_keeps_sources():
    t0 = datetime(2023, 11, 22, 21, 36, tzinfo=timezone.utc)
    t_sub1 = datetime(2023, 11, 23, 17, 30, tzinfo=timezone.utc)
    t_sub2 = datetime(2023, 11, 24, 10, 0, tzinfo=timezone.utc)
    a1 = CMEAnalysis(
        associated_cme_id="CME-1",
        submission_time=t_sub1,
        as_of_basis="submission_time",
        time21_5=t0,
        speed=665.0,
        latitude=-31.0,
        longitude=6.0,
        half_angle=49.0,
        catalog="M2M_CATALOG",
    )
    a1_dup = a1.model_copy(update={"catalog": "SWRC_CATALOG"})
    a2_later = a1.model_copy(update={"submission_time": t_sub2, "speed": 700.0})

    deduped = dedupe_analyses([a1, a1_dup, a2_later], as_of=t_sub1)
    assert len(deduped) == 1
    assert deduped[0].sources == ("M2M_CATALOG", "SWRC_CATALOG")


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_REASON)
def test_fixed_point_target_distance_converges():
    t_ref = datetime(2023, 11, 22, 21, 36, tzinfo=timezone.utc)
    dist_earth, lon_e, _, iters_e = solve_target_arrival_geometry(
        "earth", t_ref, v0_kms=665.0, priors=EnsembleConfig().priors, r0_km=DEFAULT_R0_KM
    )
    dist_mars, _, _, iters_m = solve_target_arrival_geometry(
        "mars", t_ref, v0_kms=642.0, priors=EnsembleConfig().priors, r0_km=DEFAULT_R0_KM
    )
    assert iters_e < 8
    assert iters_m < 8
    assert abs(lon_e) < 0.01
    assert 1.45e8 < dist_earth < 1.52e8
    assert 2.0e8 < dist_mars < 2.5e8


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_REASON)
def test_ensemble_5000_performance_and_npz_persistence(tmp_path: Path):
    t_ref = datetime(2023, 11, 23, 0, 0, tzinfo=timezone.utc)
    t_sub = datetime(2023, 11, 23, 17, 30, tzinfo=timezone.utc)
    analysis = CMEAnalysis(
        associated_cme_id="2023-11-22T21:36:00-CME-001",
        submission_time=t_sub,
        as_of_basis="submission_time",
        time21_5=t_ref,
        speed=665.0,
        latitude=-31.0,
        longitude=6.0,
        half_angle=49.0,
    )
    cfg = EnsembleConfig(out_dir=tmp_path)
    t0 = time.perf_counter()
    summary, arrays = run_cme_ensemble(analysis, target="earth", as_of=t_sub, n=5000, seed=42, config=cfg)
    elapsed = time.perf_counter() - t0

    assert elapsed < 0.5, f"5000-member ensemble took {elapsed:.3f}s (target < 0.3s compute)"
    assert summary.hit_prob > 0
    assert summary.quantiles_arrival is not None
    assert summary.thinned_points_ref is not None
    assert Path(summary.thinned_points_ref).exists()
    assert (tmp_path / f"{summary.ensemble_id.replace(':', '-')}.npz").exists()
    thinned = np.load(summary.thinned_points_ref)
    assert len(thinned["arrival_hours"]) == 500

    # Miss case -> hit_prob == 0 and quantiles_arrival is None
    miss_analysis = analysis.model_copy(update={"longitude": 180.0, "half_angle": 10.0})
    miss_summary, _ = run_cme_ensemble(
        miss_analysis, target="earth", as_of=t_sub, n=500, seed=1, config=cfg, ensemble_id="miss_test"
    )
    assert miss_summary.hit_prob == 0.0
    assert miss_summary.quantiles_arrival is None


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_REASON)
def test_assimilation_modes_and_ess_collapse(tmp_path: Path):
    t_ref = datetime(2023, 11, 23, 0, 0, tzinfo=timezone.utc)
    t_sub = datetime(2023, 11, 23, 17, 30, tzinfo=timezone.utc)
    analysis = CMEAnalysis(
        associated_cme_id="2023-11-22T21:36:00-CME-001",
        submission_time=t_sub,
        as_of_basis="submission_time",
        time21_5=t_ref,
        speed=665.0,
        latitude=-31.0,
        longitude=6.0,
        half_angle=49.0,
    )
    track = ObserverTrack.from_horizons_json(STEREOA_FIXTURE, name="STEREO A")
    cfg = EnsembleConfig(out_dir=tmp_path, observer_tracks={"stereo a": track})
    prior, arrays = run_cme_ensemble(analysis, target="earth", as_of=t_sub, n=2000, seed=7, config=cfg)

    # STEREO-A can also be targeted directly using its ObserverTrack for hit/flank/miss
    sta_summary, _ = run_cme_ensemble(
        analysis, target="stereo a", as_of=t_sub, n=500, seed=7, config=cfg, ensemble_id="sta_target"
    )
    assert 0.0 <= sta_summary.hit_prob <= 1.0

    ips = IPS(
        activity_id="IPS-STA",
        location="STEREO A",
        event_time=datetime(2023, 11, 25, 4, 30, tzinfo=timezone.utc),
        submission_time=datetime(2023, 11, 29, 16, 34, tzinfo=timezone.utc),
        as_of_basis="submission_time",
    )
    # In published mode before Nov 29 submission_time -> rejected
    with pytest.raises(ValueError, match="not usable"):
        assimilate_shock(
            prior, arrays, analysis, ips, as_of=datetime(2023, 11, 25, 6, 0, tzinfo=timezone.utc), config=cfg
        )

    # In latency mode (default 2.0h): event_time 04:30Z -> usable at 06:30Z, rejected at 06:00Z
    with pytest.raises(ValueError, match="not usable"):
        assimilate_shock(
            prior,
            arrays,
            analysis,
            ips,
            as_of=datetime(2023, 11, 25, 6, 0, tzinfo=timezone.utc),
            obs_mode="latency",
            config=cfg,
        )
    post_lat, _ = assimilate_shock(
        prior,
        arrays,
        analysis,
        ips,
        as_of=datetime(2023, 11, 25, 6, 30, tzinfo=timezone.utc),
        obs_mode="latency",
        seed=7,
        config=cfg,
    )
    assert post_lat.prior_ref == prior.ensemble_id

    # In idealized mode at Nov 25 06:00Z -> allowed, with regularized resampling
    post, outcome = assimilate_shock(
        prior,
        arrays,
        analysis,
        ips,
        as_of=datetime(2023, 11, 25, 6, 0, tzinfo=timezone.utc),
        obs_mode="idealized",
        seed=7,
        config=cfg,
    )
    assert post.prior_ref == prior.ensemble_id
    assert post.ess == outcome.ess_before
    assert outcome.ess_after == 2000.0
    assert 0 < outcome.n_unique_before_jitter < 2000

    # Extreme outlier shock -> ESS collapse triggers fallback
    outlier_ips = ips.model_copy(update={"event_time": t_ref + timedelta(hours=180)})
    _, outlier_outcome = assimilate_shock(
        prior,
        arrays,
        analysis,
        outlier_ips,
        as_of=datetime(2023, 12, 15, 0, 0, tzinfo=timezone.utc),
        obs_mode="idealized",
        seed=7,
        config=cfg,
    )
    assert outlier_outcome.ess_collapsed is True


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_REASON)
def test_day1_fixture_ensembles_run_end_to_end(tmp_path: Path):
    ds = NormalizedDataset.model_validate_json(DAY1_FIXTURE.read_text(encoding="utf-8"))
    cfg = EnsembleConfig(out_dir=tmp_path)
    t_end = datetime(2023, 12, 10, 0, 0, tzinfo=timezone.utc)
    analyses = dedupe_analyses(ds.cme_analyses or [], as_of=t_end)
    by_cme = {d.analysis.associated_cme_id: d.analysis for d in analyses}

    s_mars, _ = run_cme_ensemble(
        by_cme["2023-11-15T06:36:00-CME-001"], target="mars", as_of=t_end, n=5000, seed=0, config=cfg
    )
    s_earth, _ = run_cme_ensemble(
        by_cme["2023-11-22T21:36:00-CME-001"], target="earth", as_of=t_end, n=5000, seed=0, config=cfg
    )
    assert 0.0 <= s_mars.hit_prob <= 1.0
    assert 0.0 <= s_earth.hit_prob <= 1.0
