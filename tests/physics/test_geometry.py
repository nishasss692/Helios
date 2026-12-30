import json
from datetime import datetime, timezone
from pathlib import Path

import pytest

from core.physics.geometry import (
    DEFAULT_EPHEMERIS_DIR,
    DEFAULT_EPHEMERIS_FILE,
    GeometryConfig,
    body_states,
    compute_geometry_series,
)
from core.physics.missions import resolve_target_body

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "horizons_nov2023.json"
HAS_DE440S = (DEFAULT_EPHEMERIS_DIR / DEFAULT_EPHEMERIS_FILE).exists()
SKIP_REASON = f"{DEFAULT_EPHEMERIS_FILE} not found in {DEFAULT_EPHEMERIS_DIR}"


def test_resolve_target_body():
    assert resolve_target_body("mars-demo") == "mars"
    assert resolve_target_body("earth-demo") == "earth"
    with pytest.raises(KeyError):
        resolve_target_body("unknown-mission")


def test_missing_ephemeris_raises_without_network(tmp_path: Path):
    cfg = GeometryConfig(ephemeris_dir=tmp_path)
    t0 = datetime(2023, 11, 18, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(FileNotFoundError, match="de440s.bsp"):
        compute_geometry_series("mars-demo", t0, t0, config=cfg)


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_REASON)
def test_matches_jpl_horizons_nov2023_fixture():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    for rec in fixture["records"]:
        ts = datetime.fromisoformat(rec["timestamp_utc"].replace("Z", "+00:00"))
        g = compute_geometry_series("mars-demo", ts, ts)
        sep_err = abs(g.sep_angle_deg[0] - rec["sep_angle_deg"])
        lt_err = abs(g.light_time_s[0] - rec["light_time_s"])
        assert sep_err < 0.01, f"SEP mismatch at {ts}: {sep_err} deg"
        assert lt_err < 0.5, f"Light-time mismatch at {ts}: {lt_err} s"


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_REASON)
def test_nov2023_mars_conjunction_occlusion_and_stations():
    start = datetime(2023, 11, 1, 0, 0, tzinfo=timezone.utc)
    end = datetime(2023, 11, 30, 23, 50, tzinfo=timezone.utc)
    g = compute_geometry_series("mars-demo", start, end, config=GeometryConfig(step_minutes=60))

    assert set(g.positions_au.keys()) == {"sun", "earth", "moon", "mars"}
    assert set(g.station_visible.keys()) == {"dss-goldstone", "dss-madrid", "dss-canberra"}
    assert any(g.occluded)
    assert not all(g.occluded)
    for vis in g.station_visible.values():
        assert any(vis) and not all(vis)

    assert len(g.conjunction_windows) == 1
    cw = g.conjunction_windows[0]
    assert cw.min_sep_deg < 0.2
    assert cw.moratorium_start is not None and cw.moratorium_end is not None
    assert cw.moratorium_start <= datetime(2023, 11, 11, 0, 0, tzinfo=timezone.utc)
    assert cw.moratorium_end >= datetime(2023, 11, 25, 0, 0, tzinfo=timezone.utc)


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_REASON)
def test_body_states_speeds_and_horizons_consistency():
    fixture = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    rec = fixture["records"][0]
    ts = datetime.fromisoformat(rec["timestamp_utc"].replace("Z", "+00:00"))
    res = body_states(ts)

    bodies = res["bodies"]
    assert set(bodies.keys()) == {"sun", "earth", "mars", "moon"}
    assert bodies["sun"]["distance_sun_au"] == 0.0
    assert bodies["sun"]["speed_kms"] == 0.0
    assert 29.2 <= bodies["earth"]["speed_kms"] <= 30.3
    assert 21.9 <= bodies["mars"]["speed_kms"] <= 26.5
    assert 0.98 <= bodies["earth"]["distance_sun_au"] <= 1.02
    assert 1.38 <= bodies["mars"]["distance_sun_au"] <= 1.67

    lt_err = abs(res["earth_mars_light_time_s"] - rec["light_time_s"])
    assert lt_err < 0.5
    assert abs(res["earth_mars_distance_au"] * 499.00478 - res["earth_mars_light_time_s"]) < 0.1
