from datetime import datetime, timedelta, timezone

import pytest
from pydantic import ValidationError

from core.contracts import (
    Action,
    Assignment,
    EnsembleSummary,
    GeometrySeries,
    Job,
    JobType,
    Quantiles,
    RiskSeries,
    SchedulePlan,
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
