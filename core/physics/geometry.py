"""Orbital geometry engine using Skyfield (DE440s). OWNER: Person A.

Uses ``de440s.bsp`` from ``data/ephemeris/`` (never downloaded at runtime/test time).
Because ``de440s.bsp`` provides ``MARS_BARYCENTER`` (NAIF ID 4) and no separate ``MARS`` (499)
segment, ``mars`` resolves to ``mars barycenter``.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np
from skyfield.api import Loader, wgs84

from core.contracts import ConjunctionWindow, GeometrySeries
from core.physics.missions import resolve_target_body

DEFAULT_EPHEMERIS_DIR = Path("data/ephemeris")
DEFAULT_EPHEMERIS_FILE = "de440s.bsp"

BODY_RADII_KM: dict[str, float] = {
    "sun": 695_700.0,
    "moon": 1_737.4,
    "mars": 3_389.5,
}
_SKYFIELD_BODY_NAMES: dict[str, str] = {
    "sun": "sun",
    "earth": "earth",
    "moon": "moon",
    "mars": "mars barycenter",
}


@dataclass(frozen=True)
class DeepSpaceStation:
    station_id: str
    lat_deg: float
    lon_deg: float
    elevation_m: float


DEFAULT_STATIONS: tuple[DeepSpaceStation, ...] = (
    DeepSpaceStation("dss-goldstone", lat_deg=35.4267, lon_deg=-116.8900, elevation_m=1001.0),
    DeepSpaceStation("dss-madrid", lat_deg=40.4314, lon_deg=-4.2480, elevation_m=830.0),
    DeepSpaceStation("dss-canberra", lat_deg=-35.4014, lon_deg=148.9817, elevation_m=680.0),
)


@dataclass(frozen=True)
class GeometryConfig:
    step_minutes: int = 10
    min_elevation_deg: float = 10.0
    occlusion_margin_deg: float = 0.1
    conjunction_sep_threshold_deg: float = 5.0
    moratorium_sep_threshold_deg: float = 2.2
    moratorium_pad_hours: float = 0.0
    stations: tuple[DeepSpaceStation, ...] = field(default_factory=lambda: DEFAULT_STATIONS)
    ephemeris_dir: Path = DEFAULT_EPHEMERIS_DIR
    ephemeris_file: str = DEFAULT_EPHEMERIS_FILE


def _require_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("datetime must be timezone-aware (UTC). Naive datetimes are rejected.")
    return dt.astimezone(timezone.utc)


def _load_ephemeris(ephemeris_dir: Path, ephemeris_file: str):
    bsp_path = ephemeris_dir / ephemeris_file
    if not bsp_path.exists():
        raise FileNotFoundError(
            f"Ephemeris file not found at {bsp_path}. Download {ephemeris_file} into {ephemeris_dir} first."
        )
    loader = Loader(str(ephemeris_dir), verbose=False)
    ts = loader.timescale()
    eph = loader(ephemeris_file)
    return ts, eph


def _build_timestamps(start: datetime, end: datetime, step_minutes: int) -> list[datetime]:
    if end < start:
        raise ValueError("end must be >= start")
    if step_minutes <= 0:
        raise ValueError("step_minutes must be > 0")
    step = timedelta(minutes=step_minutes)
    out: list[datetime] = []
    cur = start
    while cur <= end:
        out.append(cur)
        cur += step
    return out


def _detect_conjunction_windows(
    timestamps: list[datetime],
    sep_deg: np.ndarray,
    config: GeometryConfig,
) -> list[ConjunctionWindow]:
    below = sep_deg < config.conjunction_sep_threshold_deg
    windows: list[ConjunctionWindow] = []
    n = len(timestamps)
    i = 0
    while i < n:
        if not below[i]:
            i += 1
            continue
        j = i
        while j + 1 < n and below[j + 1]:
            j += 1
        seg_sep = sep_deg[i : j + 1]
        min_sep = float(np.min(seg_sep))

        mor_mask = seg_sep < config.moratorium_sep_threshold_deg
        step = timedelta(minutes=config.step_minutes)
        if np.any(mor_mask):
            mor_idx = np.flatnonzero(mor_mask)
            pad = timedelta(hours=config.moratorium_pad_hours)
            mor_start = timestamps[i + int(mor_idx[0])] - pad
            mor_end = timestamps[i + int(mor_idx[-1])] + pad
            if mor_end <= mor_start:
                mor_end = mor_start + step
        else:
            mor_start = None
            mor_end = None

        win_end = timestamps[j] if j > i else timestamps[j] + step
        windows.append(
            ConjunctionWindow(
                start=timestamps[i],
                end=win_end,
                min_sep_deg=min_sep,
                moratorium_start=mor_start,
                moratorium_end=mor_end,
            )
        )
        i = j + 1
    return windows


def compute_geometry_series(
    mission_id: str,
    start: datetime,
    end: datetime,
    config: GeometryConfig | None = None,
) -> GeometrySeries:
    """Compute a ``GeometrySeries`` over ``[start, end]`` using Skyfield DE440s."""
    cfg = config or GeometryConfig()
    start_utc = _require_utc(start)
    end_utc = _require_utc(end)
    timestamps = _build_timestamps(start_utc, end_utc, cfg.step_minutes)

    target_name = resolve_target_body(mission_id)
    ts, eph = _load_ephemeris(cfg.ephemeris_dir, cfg.ephemeris_file)
    sf_times = ts.from_datetimes(timestamps)

    sun = eph[_SKYFIELD_BODY_NAMES["sun"]]
    earth = eph[_SKYFIELD_BODY_NAMES["earth"]]
    moon = eph[_SKYFIELD_BODY_NAMES["moon"]]
    mars = eph[_SKYFIELD_BODY_NAMES["mars"]]
    bodies = {"sun": sun, "earth": earth, "moon": moon, "mars": mars}
    probe = bodies[target_name]

    # Heliocentric positions in AU
    positions_au: dict[str, list[tuple[float, float, float]]] = {}
    for name, body in bodies.items():
        if name == "sun":
            positions_au[name] = [(0.0, 0.0, 0.0)] * len(timestamps)
        else:
            xyz = (body - sun).at(sf_times).xyz.au
            positions_au[name] = [
                (float(xyz[0, k]), float(xyz[1, k]), float(xyz[2, k])) for k in range(len(timestamps))
            ]

    earth_at_t = earth.at(sf_times)
    obs_sun = earth_at_t.observe(sun)
    obs_probe = earth_at_t.observe(probe)

    if target_name == "sun":
        sep_deg = np.zeros(len(timestamps), dtype=float)
    else:
        sep_deg = np.asarray(obs_sun.separation_from(obs_probe).degrees, dtype=float)
    light_time_s = np.asarray(obs_probe.light_time * 86400.0, dtype=float)

    # Angular occlusion by Sun, Moon, or Mars (when in front of the probe)
    d_probe_km = np.asarray(obs_probe.distance().km, dtype=float)
    occluded = np.zeros(len(timestamps), dtype=bool)
    for blocker_name, radius_km in BODY_RADII_KM.items():
        if blocker_name == target_name:
            continue
        obs_blocker = earth_at_t.observe(bodies[blocker_name])
        d_blocker_km = np.asarray(obs_blocker.distance().km, dtype=float)
        sep_blocker_deg = np.asarray(obs_blocker.separation_from(obs_probe).degrees, dtype=float)
        ang_radius_deg = np.degrees(np.arcsin(np.clip(radius_km / d_blocker_km, 0.0, 1.0)))
        in_front = d_blocker_km < d_probe_km
        occluded |= in_front & (sep_blocker_deg <= ang_radius_deg + cfg.occlusion_margin_deg)

    # Topocentric station visibility
    station_visible: dict[str, list[bool]] = {}
    for st in cfg.stations:
        topo = earth + wgs84.latlon(st.lat_deg, st.lon_deg, elevation_m=st.elevation_m)
        alt, _, _ = topo.at(sf_times).observe(probe).apparent().altaz()
        alt_deg = np.asarray(alt.degrees, dtype=float)
        station_visible[st.station_id] = [bool(x >= cfg.min_elevation_deg) for x in alt_deg]

    conjunction_windows = _detect_conjunction_windows(timestamps, sep_deg, cfg)

    return GeometrySeries(
        mission_id=mission_id,
        timestamps=timestamps,
        positions_au=positions_au,
        sep_angle_deg=[float(x) for x in sep_deg],
        light_time_s=[float(x) for x in light_time_s],
        occluded=[bool(x) for x in occluded],
        station_visible=station_visible,
        conjunction_windows=conjunction_windows,
    )


def earth_link_geometry(
    start: datetime,
    end: datetime,
    config: GeometryConfig | None = None,
    mission_id: str = "earth-demo",
) -> GeometrySeries:
    """Earth-link GeometrySeries: uses Mars-demo ephemeris positions with Earth link clear of solar conjunction."""
    cfg = config or GeometryConfig(step_minutes=60)
    g_raw = compute_geometry_series("mars-demo", start, end, cfg)
    n = len(g_raw.timestamps)
    return g_raw.model_copy(
        update={
            "mission_id": mission_id,
            "sep_angle_deg": [180.0] * n,
            "light_time_s": [5.0] * n,
            "occluded": [False] * n,
            "station_visible": {"dss-a": [True] * n},
            "conjunction_windows": [],
        }
    )


def body_states(
    as_of: datetime,
    bodies: tuple[str, ...] = ("sun", "earth", "mars", "moon"),
    config: GeometryConfig | None = None,
) -> dict[str, object]:
    """Return heliocentric positions (AU), Sun distances (AU), speeds (km/s), and Earth-Mars link metrics at ``as_of``."""
    cfg = config or GeometryConfig()
    cutoff = _require_utc(as_of)
    ts, eph = _load_ephemeris(cfg.ephemeris_dir, cfg.ephemeris_file)
    sf_t = ts.from_datetimes([cutoff])

    sun = eph[_SKYFIELD_BODY_NAMES["sun"]]
    earth = eph[_SKYFIELD_BODY_NAMES["earth"]]
    mars = eph[_SKYFIELD_BODY_NAMES["mars"]]

    states: dict[str, dict[str, object]] = {}
    for name in bodies:
        key = name.strip().lower()
        if key not in _SKYFIELD_BODY_NAMES:
            raise KeyError(f"Unsupported body {name!r}; expected one of {tuple(_SKYFIELD_BODY_NAMES)}")
        if key == "sun":
            states[key] = {
                "position_au": [0.0, 0.0, 0.0],
                "distance_sun_au": 0.0,
                "speed_kms": 0.0,
            }
            continue
        body_obj = eph[_SKYFIELD_BODY_NAMES[key]]
        rel = (body_obj - sun).at(sf_t)
        xyz = rel.xyz.au[:, 0]
        vel = rel.velocity.km_per_s[:, 0]
        pos_list = [float(xyz[0]), float(xyz[1]), float(xyz[2])]
        states[key] = {
            "position_au": pos_list,
            "distance_sun_au": float(np.linalg.norm(xyz)),
            "speed_kms": float(np.linalg.norm(vel)),
        }

    obs_mars = earth.at(sf_t).observe(mars)
    earth_mars_distance_au = float(obs_mars.distance().au[0])
    earth_mars_light_time_s = float(obs_mars.light_time[0] * 86400.0)

    return {
        "as_of": cutoff.isoformat(),
        "bodies": states,
        "earth_mars_distance_au": earth_mars_distance_au,
        "earth_mars_light_time_s": earth_mars_light_time_s,
    }
