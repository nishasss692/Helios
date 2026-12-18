from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from core.benchmarks.jobs_generator import generate_synthetic_queue
from core.benchmarks.metrics import aggregate_plan_scores, score_plan
from core.benchmarks.planners import run_helios_planner, run_naive_planner, run_rule_based_planner
from core.benchmarks.run_benchmark import run_benchmark
from core.benchmarks.truth import build_truth_mask
from core.contracts import EnsembleSummary, GeometrySeries
from core.ingestion.normalize import CMEAnalysis
from core.risk_scheduler import EnsembleRiskInput, RiskConfig

T0 = datetime(2023, 6, 1, 0, 0, tzinfo=timezone.utc)


def _tiny_geometry(hours: int = 96) -> GeometrySeries:
    ts = [T0 + timedelta(hours=i) for i in range(hours)]
    return GeometrySeries(
        mission_id="earth-demo",
        timestamps=ts,
        positions_au={"earth": [(1.0, 0.0, 0.0)] * hours},
        sep_angle_deg=[180.0] * hours,
        light_time_s=[5.0] * hours,
        occluded=[False] * hours,
        station_visible={"dss-a": [True] * hours},
        conjunction_windows=[],
    )


def test_truth_mask_planners_metrics_and_bootstrap():
    g = _tiny_geometry(96)
    q = generate_synthetic_queue("earth-demo", T0, horizon_hours=96, seed=1)
    assert q == generate_synthetic_queue("earth-demo", T0, horizon_hours=96, seed=1)

    obs_shock = T0 + timedelta(hours=40)
    truth = build_truth_mask(g.timestamps, g, obs_shock_time=obs_shock, duration_h=24.0)
    assert sum(truth) == 24
    assert truth[39] is False and truth[40] is True and truth[63] is True and truth[64] is False

    rcfg = RiskConfig()
    p_naive = run_naive_planner(q, g, rcfg, seed=1)
    p_rule = run_rule_based_planner(q, g, rcfg, enlil_est=obs_shock, margin_h=6.0, duration_h=24.0, seed=1)

    summary = EnsembleSummary(
        ensemble_id="e1", cme_id="c1", target="earth", as_of=T0, n=50, seed=1, hit_prob=1.0
    )
    arrays = {
        "v0": np.full(50, 900.0),
        "w": np.full(50, 500.0),
        "gamma": np.full(50, 0.4e-7),
        "arrival_hours": np.full(50, 40.0),
        "arrival_speed_kms": np.full(50, 750.0),
        "is_hit": np.ones(50, dtype=bool),
        "cme_lon_deg": np.zeros(50),
        "cme_lat_deg": np.zeros(50),
        "half_angle_deg": np.full(50, 35.0),
    }
    analysis = CMEAnalysis(
        associated_cme_id="c1", submission_time=T0, as_of_basis="submission_time", time21_5=T0
    )
    p_hel, _ = run_helios_planner(q, g, rcfg, [EnsembleRiskInput(summary, arrays, analysis)], seed=1)

    s_naive = score_plan(p_naive, q, truth, g.timestamps)
    s_rule = score_plan(p_rule, q, truth, g.timestamps)
    s_hel = score_plan(p_hel, q, truth, g.timestamps)
    assert s_rule.critical_commands_exposed_h == 0
    assert s_hel.critical_commands_exposed_h == 0
    assert s_naive.delivered_value >= 0.0

    agg = aggregate_plan_scores([s_hel, s_rule], seed=0)
    lo, est, hi = agg["delivered_value"][1], agg["delivered_value"][0], agg["delivered_value"][2]
    assert lo <= est <= hi


def test_run_benchmark_refuses_2024_without_final():
    with pytest.raises(PermissionError, match="--final"):
        run_benchmark(year=2024, final=False)
