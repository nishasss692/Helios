from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from core.contracts import (
    CONTRACT_VERSION,
    Action,
    Assignment,
    ConjunctionWindow,
    EnsembleSummary,
    GeometrySeries,
    Job,
    JobType,
    Moratorium,
    Quantiles,
    RiskSeries,
    SchedulePlan,
    StationCapacity,
    TimeQuantiles,
)

T0 = datetime(2023, 11, 11, tzinfo=timezone.utc)


def roundtrip(model):
    return type(model).model_validate_json(model.model_dump_json())


def test_geometry_roundtrip_and_length_check():
    ts = [T0 + timedelta(minutes=10 * i) for i in range(3)]
    g = GeometrySeries(
        mission_id="mars-demo", timestamps=ts,
        positions_au={"mars": [(1.0, 0.0, 0.0)] * 3},
        sep_angle_deg=[1.0, 1.1, 1.2], light_time_s=[1200.0] * 3, occluded=[True] * 3,
        station_visible={"dss-a": [True, True, False]},
    )
    assert roundtrip(g) == g
    with pytest.raises(ValidationError):
        GeometrySeries(**{**g.model_dump(), "sep_angle_deg": [1.0]})


def test_naive_datetime_rejected():
    with pytest.raises(ValidationError):
        Job(id="j", type=JobType.SCIENCE_DOWNLINK, size_mb=1, value=1,
            earliest_start=datetime(2023, 1, 1), deadline=datetime(2023, 1, 2), max_loss_prob=0.1)


def test_quantiles_must_be_monotone():
    with pytest.raises(ValidationError):
        Quantiles(p05=2, p25=1, p50=3, p75=4, p95=5)
    t = [T0 + timedelta(hours=h) for h in (1, 2, 3, 4, 5)]
    assert TimeQuantiles(p05=t[0], p25=t[1], p50=t[2], p75=t[3], p95=t[4])


def test_ensemble_and_risk_and_plan_roundtrip():
    e = EnsembleSummary(ensemble_id="e1", cme_id="c1", target="earth", as_of=T0, n=5000, seed=1, hit_prob=0.6)
    assert roundtrip(e) == e
    hours = [T0 + timedelta(hours=i) for i in range(2)]
    r = RiskSeries(mission_id="m", as_of=T0, config_version="v0", hours=hours,
                   r_total=[0.1, 0.2], p_geom=[0.1, 0.1], p_los_cme=[0, 0], p_local=[0, 0], p_ground=[0, 0.1])
    assert roundtrip(r) == r
    with pytest.raises(ValidationError):
        RiskSeries(**{**r.model_dump(), "r_total": [0.1, 1.5]})
    a = Assignment(job_id="j", action=Action.HOLD_UNTIL, window_start=hours[1], window_end=hours[1],
                   expected_value=1.0, loss_prob=0.05, risk_value=0.2, rationale="CME risk window")
    p = SchedulePlan(plan_id="p", mission_id="m", as_of=T0, seed=0, config_version="v0", assignments=[a])
    assert roundtrip(p) == p


def test_contract_version_bumped():
    assert CONTRACT_VERSION == "0.1.1"


def test_conjunction_moratorium_and_station_capacity_windows():
    t1 = T0 + timedelta(hours=1)
    t2 = T0 + timedelta(hours=2)
    cw = ConjunctionWindow(start=T0, end=t2, min_sep_deg=1.5, moratorium_start=T0, moratorium_end=t1)
    assert cw.end > cw.start
    with pytest.raises(ValidationError):
        ConjunctionWindow(start=t1, end=T0, min_sep_deg=1.5)
    with pytest.raises(ValidationError):
        ConjunctionWindow(start=T0, end=t2, min_sep_deg=1.5, moratorium_start=t1, moratorium_end=T0)
    with pytest.raises(ValidationError):
        Moratorium(start=t1, end=T0, reason="bad window")
    with pytest.raises(ValidationError):
        StationCapacity(station="dss-a", start=t1, end=t1, capacity_mb=100.0)


def test_assignment_window_order():
    t1 = T0 + timedelta(hours=1)
    with pytest.raises(ValidationError):
        Assignment(
            job_id="j", action=Action.HOLD_UNTIL, window_start=t1, window_end=T0,
            expected_value=1.0, loss_prob=0.05, risk_value=0.2, rationale="bad window",
        )


def test_ensemble_prob_sum_and_zero_hit_arrival():
    t = [T0 + timedelta(hours=h) for h in (1, 2, 3, 4, 5)]
    tq = TimeQuantiles(p05=t[0], p25=t[1], p50=t[2], p75=t[3], p95=t[4])
    e = EnsembleSummary(
        ensemble_id="e1", cme_id="c1", target="mars", as_of=T0, n=100, seed=1,
        hit_prob=0.6, flank_prob=0.4, quantiles_arrival=tq,
    )
    assert e.hit_prob + e.flank_prob == 1.0
    with pytest.raises(ValidationError):
        EnsembleSummary(
            ensemble_id="e1", cme_id="c1", target="mars", as_of=T0, n=100, seed=1,
            hit_prob=0.7, flank_prob=0.4,
        )
    with pytest.raises(ValidationError):
        EnsembleSummary(
            ensemble_id="e1", cme_id="c1", target="mars", as_of=T0, n=100, seed=1,
            hit_prob=0.0, flank_prob=0.2, quantiles_arrival=tq,
        )


def test_risk_series_uncertainty_bands():
    hours = [T0 + timedelta(hours=i) for i in range(2)]
    base = dict(
        mission_id="m", as_of=T0, config_version="v0", hours=hours,
        r_total=[0.2, 0.3], p_geom=[0.1, 0.1], p_los_cme=[0.0, 0.0],
        p_local=[0.0, 0.0], p_ground=[0.1, 0.2],
    )
    r = RiskSeries(**base, r_total_p05=[0.1, 0.2], r_total_p95=[0.3, 0.4])
    assert roundtrip(r) == r
    with pytest.raises(ValidationError):
        RiskSeries(**base, r_total_p05=[0.1])
    with pytest.raises(ValidationError):
        RiskSeries(**base, r_total_p95=[0.3, 1.2])
