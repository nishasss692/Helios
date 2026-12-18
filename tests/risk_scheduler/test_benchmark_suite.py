from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from core.benchmarks.jobs_generator import generate_synthetic_queue
from core.benchmarks.metrics import aggregate_plan_scores, score_plan
from core.benchmarks.planners import (
    replan_after_observation,
    run_helios_planner,
    run_naive_planner,
    run_oracle_planner,
    run_rule_based_planner,
)
from core.benchmarks.run_benchmark import load_year_events_with_audit, run_benchmark
from core.benchmarks.truth import build_truth_mask
from core.contracts import Action, EnsembleSummary, GeometrySeries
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
    g = _tiny_geometry(120)
    q = generate_synthetic_queue("earth-demo", T0, horizon_hours=120, seed=1, arrival_anchor_h=48.0)
    assert q == generate_synthetic_queue("earth-demo", T0, horizon_hours=120, seed=1, arrival_anchor_h=48.0)

    obs_shock = T0 + timedelta(hours=48)
    truth = build_truth_mask(g.timestamps, g, obs_shock_time=obs_shock, duration_h=24.0)
    assert sum(truth) == 24
    assert truth[47] is False and truth[48] is True and truth[71] is True and truth[72] is False

    rcfg = RiskConfig()
    p_naive = run_naive_planner(q, g, rcfg, seed=1)
    p_rule = run_rule_based_planner(q, g, rcfg, enlil_est=obs_shock, margin_h=6.0, duration_h=24.0, seed=1)
    p_rule_fb = run_rule_based_planner(q, g, rcfg, enlil_est=None, margin_h=6.0, duration_h=24.0, seed=1)
    assert p_rule_fb.config_version == "rule_fallback_to_naive"
    assert p_rule_fb.assignments == p_naive.assignments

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

    s_oracle = score_plan(run_oracle_planner(q, g, rcfg, truth, seed=1), q, truth, g.timestamps)
    s_naive = score_plan(p_naive, q, truth, g.timestamps)
    p_hel_zero, _ = run_helios_planner(
        q, g, rcfg, [EnsembleRiskInput(summary, arrays, analysis)], seed=1, risk_aversion=0.0
    )
    s_hel_zero = score_plan(p_hel_zero, q, truth, g.timestamps)
    assert s_hel_zero.on_time_utility == s_naive.on_time_utility
    assert s_hel_zero.critical_commands_exposed_h == s_naive.critical_commands_exposed_h
    s_rule = score_plan(p_rule, q, truth, g.timestamps)
    s_hel = score_plan(p_hel, q, truth, g.timestamps)
    assert s_oracle.critical_commands_exposed_h == 0
    assert s_oracle.on_time_utility >= s_naive.on_time_utility
    assert s_rule.critical_commands_exposed_h == 0
    assert s_hel.critical_commands_exposed_h == 0
    assert s_naive.delivered_value >= 0.0

    agg = aggregate_plan_scores([s_hel, s_rule], seed=0)
    lo, est, hi = agg["on_time_utility"][1], agg["on_time_utility"][0], agg["on_time_utility"][2]
    assert lo <= est <= hi
    assert s_hel.late_delivery == 0

    # Regression test: replan_after_observation freezes jobs started before obs_as_of
    obs_as_of = T0 + timedelta(hours=50)
    started_before = [a for a in p_hel.assignments if a.window_start is not None and a.window_start < obs_as_of]
    p_replan = replan_after_observation(
        p_hel, q, obs_as_of, g, rcfg, [EnsembleRiskInput(summary, arrays, analysis)], seed=1
    )
    replan_by_id = {a.job_id: a for a in p_replan.assignments}
    for a in started_before:
        assert replan_by_id[a.job_id] == a
        assert replan_by_id[a.job_id].action != Action.DEFER


def test_run_benchmark_refuses_2024_without_final():
    with pytest.raises(PermissionError, match="--final"):
        run_benchmark(year=2024, final=False)


def test_label_audit_excludes_uncertain_false_alarms(tmp_path, monkeypatch):
    import json

    from core.ingestion.normalize import CME, IPS, CMEAnalysis, EnlilSimulation, NormalizedDataset
    from core.physics.ensemble import EnsembleConfig

    monkeypatch.setattr(
        "core.benchmarks.run_benchmark.solve_target_arrival_geometry",
        lambda *args, **kwargs: (1.5e8, 0.0, 0.0, None),
    )

    t_cme = datetime(2022, 5, 1, 0, 0, tzinfo=timezone.utc)
    t_f = datetime(2022, 5, 1, 6, 0, tzinfo=timezone.utc)
    t_arr_clean = datetime(2022, 5, 4, 0, 0, tzinfo=timezone.utc)
    t_arr_unc = datetime(2022, 5, 10, 0, 0, tzinfo=timezone.utc)
    ds = NormalizedDataset(
        cmes=[
            CME(activity_id="CME-CLEAN", start_time=t_cme, submission_time=t_f, as_of_basis="submission_time"),
            CME(activity_id="CME-UNC", start_time=t_cme, submission_time=t_f, as_of_basis="submission_time"),
        ],
        cme_analyses=[
            CMEAnalysis(
                associated_cme_id="CME-CLEAN",
                submission_time=t_f,
                as_of_basis="submission_time",
                time21_5=t_cme,
                speed=700.0,
                longitude=0.0,
                latitude=0.0,
                half_angle=30.0,
                enlil_list=[
                    EnlilSimulation(
                        model_completion_time=t_f,
                        estimated_shock_arrival_time=t_arr_clean,
                        is_earth_associated=True,
                    )
                ],
            ),
            CMEAnalysis(
                associated_cme_id="CME-UNC",
                submission_time=t_f,
                as_of_basis="submission_time",
                time21_5=t_cme,
                speed=700.0,
                longitude=0.0,
                latitude=0.0,
                half_angle=30.0,
                enlil_list=[
                    EnlilSimulation(
                        model_completion_time=t_f,
                        estimated_shock_arrival_time=t_arr_unc,
                        is_earth_associated=True,
                    )
                ],
            ),
        ],
        ips=[
            IPS(
                activity_id="IPS-UNLINKED",
                event_time=t_arr_unc + timedelta(days=2),
                submission_time=t_arr_unc + timedelta(days=3),
                as_of_basis="submission_time",
                location="Earth",
                linked_events=[],
            )
        ],
    )
    (tmp_path / "donki_snapshot.json").write_text(json.dumps(ds.model_dump(mode="json")), encoding="utf-8")
    hits, clean_fa, audit, _ = load_year_events_with_audit(2022, tmp_path, EnsembleConfig(), final=False)
    assert len(hits) == 0
    assert [e.cme_id for e in clean_fa] == ["CME-CLEAN"]
    assert audit.n_clean_false_alarms == 1
    assert audit.n_uncertain == 1
    assert audit.uncertain[0].cme_id == "CME-UNC"
    assert audit.uncertain[0].nearby_earth_ips_ids == ("IPS-UNLINKED",)
