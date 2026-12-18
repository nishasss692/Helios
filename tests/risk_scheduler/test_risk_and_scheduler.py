from datetime import datetime, timedelta, timezone

import numpy as np

from core.contracts import (
    Action,
    ConjunctionWindow,
    EnsembleSummary,
    GeometrySeries,
    Job,
    JobQueueConstraints,
    JobType,
    RiskSeries,
    StationCapacity,
)
from core.ingestion.normalize import CMEAnalysis, EnlilSimulation
from core.risk_scheduler import EnsembleRiskInput, RiskConfig, compute_hourly_risk, schedule_jobs

T0 = datetime(2023, 11, 23, 0, 0, tzinfo=timezone.utc)


def _synth_geometry(
    hours: int = 12,
    sep_vals: list[float] | None = None,
    mor: bool = False,
    mission_id: str = "earth-demo",
) -> GeometrySeries:
    ts = [T0 + timedelta(hours=i) for i in range(hours)]
    seps = sep_vals or [20.0] * hours
    cws = (
        [
            ConjunctionWindow(
                start=T0,
                end=T0 + timedelta(hours=hours),
                min_sep_deg=1.0,
                moratorium_start=T0,
                moratorium_end=T0 + timedelta(hours=6),
            )
        ]
        if mor
        else []
    )
    return GeometrySeries(
        mission_id=mission_id,
        timestamps=ts,
        positions_au={"earth": [(1.0, 0.0, 0.0)] * hours, "mars": [(1.5, 0.1, 0.0)] * hours},
        sep_angle_deg=seps,
        light_time_s=[500.0] * hours,
        occluded=[False] * hours,
        station_visible={"dss-a": [True] * hours},
        conjunction_windows=cws,
    )


def test_risk_p_geom_and_hit_floor():
    g = _synth_geometry(hours=75, sep_vals=[10.0, 5.0, 3.5, 2.0, 1.0, 0.0] + [10.0] * 69, mission_id="mars-demo")
    # Mock 100-member ensemble with hit_prob=0.1, but ENLIL is_earth_associated=True -> floor 0.5
    summary = EnsembleSummary(
        ensemble_id="e1", cme_id="c1", target="earth", as_of=T0, n=100, seed=0, hit_prob=0.1
    )
    arrays = {
        "v0": np.full(100, 800.0),
        "w": np.full(100, 450.0),
        "gamma": np.full(100, 0.5e-7),
        "arrival_hours": np.full(100, 2.0),
        "arrival_speed_kms": np.full(100, 700.0),
        "is_hit": np.array([True] * 10 + [False] * 90),
        "cme_lon_deg": np.zeros(100),
        "cme_lat_deg": np.zeros(100),
        "half_angle_deg": np.full(100, 30.0),
    }
    analysis = CMEAnalysis(
        associated_cme_id="c1",
        submission_time=T0,
        as_of_basis="submission_time",
        time21_5=T0,
        enlil_list=[EnlilSimulation(model_completion_time=T0, is_earth_associated=True)],
    )
    risk, diags = compute_hourly_risk(g, T0, ensembles=[EnsembleRiskInput(summary, arrays, analysis)], config=RiskConfig())
    assert risk.p_geom[0] == 0.0
    assert 0.0 < risk.p_geom[2] < 0.5
    assert risk.p_geom[3] == 0.5
    assert risk.p_geom[5] == 1.0
    assert diags[0].floor_applied is True
    assert diags[0].effective_hit_prob == 0.5
    assert risk.p_local[2] == 0.5
    assert any(pg > 0.0 for pg in risk.p_ground)


def test_p_los_cme_decays_after_trailing_edge_passes():
    # Probe at 1.5 AU opposite Earth (sep=0 deg); fast CME passes the Earth-probe LOS
    g = GeometrySeries(
        mission_id="mars-demo",
        timestamps=[T0 + timedelta(hours=h) for h in (0, 24, 240)],
        positions_au={
            "earth": [(1.0, 0.0, 0.0)] * 3,
            "mars": [(-1.5, 0.0, 0.0)] * 3,
        },
        sep_angle_deg=[1.0, 1.0, 1.0],
        light_time_s=[1200.0] * 3,
        occluded=[False] * 3,
        station_visible={"dss-a": [True] * 3},
    )
    summary = EnsembleSummary(
        ensemble_id="e-los", cme_id="c-los", target="mars", as_of=T0, n=20, seed=0, hit_prob=1.0
    )
    arrays = {
        "v0": np.full(20, 1500.0),
        "w": np.full(20, 500.0),
        "gamma": np.full(20, 0.2e-7),
        "arrival_hours": np.full(20, 40.0),
        "arrival_speed_kms": np.full(20, 1000.0),
        "is_hit": np.ones(20, dtype=bool),
        "cme_lon_deg": np.full(20, 180.0),
        "cme_lat_deg": np.zeros(20),
        "half_angle_deg": np.full(20, 45.0),
    }
    analysis = CMEAnalysis(
        associated_cme_id="c-los",
        submission_time=T0,
        as_of_basis="submission_time",
        time21_5=T0,
    )
    risk, _ = compute_hourly_risk(g, T0, ensembles=[EnsembleRiskInput(summary, arrays, analysis)], config=RiskConfig())
    assert risk.p_los_cme[24] > 0.5
    assert risk.p_los_cme[240] == 0.0


def test_scheduler_moratorium_avoidance_capacity_infeasible_and_determinism():
    g = _synth_geometry(hours=10, mor=True)
    hours = [T0 + timedelta(hours=i) for i in range(10)]
    # Hours 0..3 high risk (0.8), hours 4..9 low risk (0.02)
    r_vals = [0.8, 0.8, 0.8, 0.8, 0.02, 0.02, 0.02, 0.02, 0.02, 0.02]
    risk = RiskSeries(
        mission_id="earth-demo",
        as_of=T0,
        config_version="risk-v0",
        hours=hours,
        r_total=r_vals,
        p_geom=[0.0] * 10,
        p_los_cme=[0.0] * 10,
        p_local=[0.0] * 10,
        p_ground=[0.0] * 10,
    )
    jobs = [
        # Blocked by moratorium 0..6 and must wait until >=6
        Job(
            id="cmd-1",
            type=JobType.CRITICAL_COMMAND,
            size_mb=50.0,
            value=100.0,
            earliest_start=T0,
            deadline=T0 + timedelta(hours=8),
            max_loss_prob=0.1,
        ),
        # Avoids high-risk 0..3 and fits in 4..6
        Job(
            id="sci-1",
            type=JobType.SCIENCE_DOWNLINK,
            size_mb=100.0,
            value=80.0,
            earliest_start=T0,
            deadline=T0 + timedelta(hours=8),
            max_loss_prob=0.1,
        ),
        # Impossible: critical command entirely inside moratorium [0, 6)
        Job(
            id="cmd-bad",
            type=JobType.CRITICAL_COMMAND,
            size_mb=50.0,
            value=90.0,
            earliest_start=T0,
            deadline=T0 + timedelta(hours=5),
            max_loss_prob=0.1,
        ),
    ]
    caps = [StationCapacity(station="dss-a", start=T0, end=T0 + timedelta(hours=10), capacity_mb=150.0)]
    queue = JobQueueConstraints(mission_id="earth-demo", as_of=T0, jobs=jobs, station_capacities=caps)

    p1 = schedule_jobs(queue, risk, g, seed=42, bandwidth_mb_per_h=50.0)
    p2 = schedule_jobs(queue, risk, g, seed=42, bandwidth_mb_per_h=50.0)
    assert p1 == p2  # deterministic

    by_id = {a.job_id: a for a in p1.assignments}
    assert by_id["cmd-1"].action == Action.HOLD_UNTIL
    assert by_id["cmd-1"].window_start >= T0 + timedelta(hours=6)
    assert by_id["sci-1"].window_start >= T0 + timedelta(hours=4)
    assert [inf.job_id for inf in p1.infeasible] == ["cmd-bad"]
    assert "moratorium" in p1.infeasible[0].reason.lower()


def test_scheduler_v12_noncritical_no_cap_risk_aversion_and_critical_fallback():
    g = _synth_geometry(hours=8, mor=False)
    hours = [T0 + timedelta(hours=i) for i in range(8)]
    # All hours have r=0.4: 1h loss=0.4 > critical max_loss_prob=0.05 and > sci max_loss_prob=0.15
    risk = RiskSeries(
        mission_id="earth-demo",
        as_of=T0,
        config_version="risk-v0",
        hours=hours,
        r_total=[0.4, 0.4, 0.1, 0.1, 0.4, 0.4, 0.4, 0.4],
        p_geom=[0.0] * 8,
        p_los_cme=[0.0] * 8,
        p_local=[0.0] * 8,
        p_ground=[0.0] * 8,
    )
    jobs = [
        # Critical command: even at lowest-risk hour (r=0.1 > 0.05), window exists so must schedule as high_risk_fallback
        Job(
            id="cmd-hr",
            type=JobType.CRITICAL_COMMAND,
            size_mb=50.0,
            value=100.0,
            earliest_start=T0,
            deadline=T0 + timedelta(hours=4),
            max_loss_prob=0.05,
        ),
        # Non-critical: r=0.4 > max_loss_prob=0.15 everywhere in [4, 6), but no hard cap so must still schedule
        Job(
            id="sci-nocap",
            type=JobType.SCIENCE_DOWNLINK,
            size_mb=50.0,
            value=80.0,
            earliest_start=T0 + timedelta(hours=4),
            deadline=T0 + timedelta(hours=6),
            max_loss_prob=0.15,
        ),
    ]
    queue = JobQueueConstraints(mission_id="earth-demo", as_of=T0, jobs=jobs)
    plan = schedule_jobs(queue, risk, g, seed=0, risk_aversion=1.0, lateness_weight=0.05)
    assert plan.infeasible == []
    by_id = {a.job_id: a for a in plan.assignments}
    assert "high_risk_fallback" in by_id["cmd-hr"].constraints_applied
    assert by_id["cmd-hr"].window_start == T0 + timedelta(hours=2)
    assert "utility_lateness" in by_id["sci-nocap"].constraints_applied
    assert by_id["sci-nocap"].window_start == T0 + timedelta(hours=4)

    # risk_aversion=0.0 ignores risk -> picks earliest hour T0 for cmd-hr (within cap=0 <= 0.05)
    plan_zero = schedule_jobs(queue, risk, g, seed=0, risk_aversion=0.0, lateness_weight=0.05)
    by_id_zero = {a.job_id: a for a in plan_zero.assignments}
    assert by_id_zero["cmd-hr"].window_start == T0
    assert "high_risk_fallback" not in by_id_zero["cmd-hr"].constraints_applied

    # Non-integer-hour deadline: scheduler must never schedule a slot ending past job.deadline
    q_frac = JobQueueConstraints(
        mission_id="earth-demo",
        as_of=T0,
        jobs=[
            Job(
                id="frac-dl",
                type=JobType.ROUTINE_TELEMETRY,
                size_mb=50.0,
                value=30.0,
                earliest_start=T0,
                deadline=T0 + timedelta(hours=2, minutes=13),
                max_loss_prob=0.30,
            )
        ],
    )
    plan_frac = schedule_jobs(q_frac, risk, g, seed=0, risk_aversion=1.0)
    assert plan_frac.assignments[0].window_end <= q_frac.jobs[0].deadline

