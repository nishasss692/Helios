"""CME ensemble propagation, hit/flank/miss classification, and shock assimilation. OWNER: Person A."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Literal

import numpy as np
from skyfield.api import Loader

from core.contracts import EnsembleSummary, Quantiles, TimeQuantiles
from core.ingestion.normalize import IPS, CMEAnalysis
from core.physics.assimilation import (
    AssimilationOutcome,
    count_unique_members,
    regularize_parameters,
    reweight_and_resample,
)
from core.physics.dbm import AU_KM, DEFAULT_R0_KM, Priors, arrival_time_s, sample_members, speed_kms
from core.physics.geometry import DEFAULT_EPHEMERIS_DIR, DEFAULT_EPHEMERIS_FILE
from core.physics.missions import resolve_target_body

ObsMode = Literal["published", "idealized"]

_OBLIQUITY_RAD = math.radians(23.4392911)
_COS_OBL = math.cos(_OBLIQUITY_RAD)
_SIN_OBL = math.sin(_OBLIQUITY_RAD)
_SKYFIELD_BODIES = {
    "sun": "sun",
    "earth": "earth",
    "moon": "moon",
    "mars": "mars barycenter",
}


@dataclass(frozen=True)
class ObserverTrack:
    """Heliocentric ICRF/J2000 position track (AU) for spacecraft not in DE440s (e.g. STEREO-A)."""

    name: str
    timestamps: tuple[datetime, ...]
    xyz_au: np.ndarray  # shape (N, 3)

    @classmethod
    def from_horizons_json(cls, path: Path, name: str | None = None) -> "ObserverTrack":
        payload = json.loads(path.read_text(encoding="utf-8"))
        records = payload["records"]
        ts = tuple(
            datetime.fromisoformat(r["timestamp_utc"].replace("Z", "+00:00")).astimezone(timezone.utc)
            for r in records
        )
        xyz = np.array([[float(r["x_au"]), float(r["y_au"]), float(r["z_au"])] for r in records], dtype=float)
        return cls(name=name or str(payload.get("target", path.stem)), timestamps=ts, xyz_au=xyz)

    def position_au_at(self, when: datetime) -> np.ndarray:
        t_utc = _require_utc(when)
        t_s = t_utc.timestamp()
        grid_s = np.array([t.timestamp() for t in self.timestamps], dtype=float)
        if t_s < grid_s[0] or t_s > grid_s[-1]:
            raise ValueError(
                f"Timestamp {t_utc.isoformat()} outside ObserverTrack {self.name!r} range "
                f"[{self.timestamps[0].isoformat()}, {self.timestamps[-1].isoformat()}]."
            )
        return np.array(
            [np.interp(t_s, grid_s, self.xyz_au[:, k]) for k in range(3)],
            dtype=float,
        )


@dataclass(frozen=True)
class EnsembleConfig:
    """Heuristic configuration for CME ensembles and shock assimilation (see docs/ASSUMPTIONS.md)."""

    config_version: str = "ensemble-v0.1"
    priors: Priors = field(default_factory=Priors)
    r0_km: float = DEFAULT_R0_KM
    sigma_lon_deg: float = 10.0
    sigma_lat_deg: float = 5.0
    sigma_half_angle_deg: float = 5.0
    flank_margin_deg: float = 10.0
    thinned_count: int = 500
    obs_sigma_h: float = 3.0
    min_ess: float = 25.0
    resample_ratio: float = 0.5
    jitter_frac: float = 0.05
    observer_tracks: dict[str, ObserverTrack] = field(default_factory=dict)
    ephemeris_dir: Path = DEFAULT_EPHEMERIS_DIR
    ephemeris_file: str = DEFAULT_EPHEMERIS_FILE
    out_dir: Path = Path("data/cache/ensembles")


@dataclass(frozen=True)
class DedupedAnalysis:
    analysis: CMEAnalysis
    sources: tuple[str, ...]


def _require_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("datetime must be timezone-aware (UTC). Naive datetimes are rejected.")
    return dt.astimezone(timezone.utc)


def dedupe_analyses(analyses: list[CMEAnalysis], as_of: datetime) -> list[DedupedAnalysis]:
    """Filter analyses to ``submission_time <= as_of`` and dedupe /CME vs /CMEAnalysis duplicates."""
    cutoff = _require_utc(as_of)
    grouped: dict[tuple[object, ...], list[CMEAnalysis]] = {}
    for a in analyses:
        if a.submission_time is None or a.submission_time > cutoff:
            continue
        key = (
            a.associated_cme_id,
            a.submission_time.isoformat(),
            a.speed,
            a.latitude,
            a.longitude,
            a.half_angle,
        )
        grouped.setdefault(key, []).append(a)

    out: list[DedupedAnalysis] = []
    for items in grouped.values():
        best = max(items, key=lambda x: len(x.enlil_list))
        sources = tuple(sorted({(x.catalog or x.link or "DONKI") for x in items}))
        out.append(DedupedAnalysis(analysis=best, sources=sources))
    return out


@lru_cache(maxsize=4)
def _cached_ephemeris(ephemeris_dir_str: str, ephemeris_file: str):
    eph_dir = Path(ephemeris_dir_str)
    bsp_path = eph_dir / ephemeris_file
    if not bsp_path.exists():
        raise FileNotFoundError(
            f"Ephemeris file not found at {bsp_path}. Download {ephemeris_file} into {eph_dir} first."
        )
    loader = Loader(str(eph_dir), verbose=False)
    return loader.timescale(), loader(ephemeris_file)


def _icrf_to_ecliptic(xyz: np.ndarray) -> np.ndarray:
    x, y, z = xyz[0], xyz[1], xyz[2]
    return np.array([x, y * _COS_OBL + z * _SIN_OBL, -y * _SIN_OBL + z * _COS_OBL], dtype=float)


def target_state_heeq(
    target_body: str,
    when: datetime,
    ephemeris_dir: Path = DEFAULT_EPHEMERIS_DIR,
    ephemeris_file: str = DEFAULT_EPHEMERIS_FILE,
    observer_track: ObserverTrack | None = None,
) -> tuple[float, float, float]:
    """Return ``(distance_km, lon_heeq_deg, lat_heeq_deg)`` of ``target_body`` at ``when``."""
    t_utc = _require_utc(when)
    ts, eph = _cached_ephemeris(str(ephemeris_dir), ephemeris_file)
    sf_t = ts.from_datetimes([t_utc])
    sun = eph[_SKYFIELD_BODIES["sun"]]
    earth = eph[_SKYFIELD_BODIES["earth"]]
    r_earth = _icrf_to_ecliptic((earth - sun).at(sf_t).xyz.au[:, 0])

    if observer_track is not None:
        r_targ = _icrf_to_ecliptic(observer_track.position_au_at(t_utc))
    else:
        key = target_body.strip().lower()
        if key not in _SKYFIELD_BODIES:
            raise KeyError(
                f"Target {target_body!r} not in DE440s; provide an ObserverTrack."
            )
        body = eph[_SKYFIELD_BODIES[key]]
        r_targ = _icrf_to_ecliptic((body - sun).at(sf_t).xyz.au[:, 0])

    dist_au = float(np.linalg.norm(r_targ))
    lon_earth = math.atan2(r_earth[1], r_earth[0])
    lon_targ = math.atan2(r_targ[1], r_targ[0])
    lon_rel_deg = (math.degrees(lon_targ - lon_earth) + 180.0) % 360.0 - 180.0
    lat_deg = math.degrees(math.asin(max(-1.0, min(1.0, r_targ[2] / dist_au))))
    return dist_au * AU_KM, lon_rel_deg, lat_deg


def solve_target_arrival_geometry(
    target_body: str,
    t_ref: datetime,
    v0_kms: float,
    priors: Priors,
    r0_km: float,
    ephemeris_dir: Path = DEFAULT_EPHEMERIS_DIR,
    ephemeris_file: str = DEFAULT_EPHEMERIS_FILE,
    observer_track: ObserverTrack | None = None,
    max_iters: int = 8,
    tol_s: float = 60.0,
) -> tuple[float, float, float, int]:
    """Fixed-point iteration for ``(distance_km, lon_heeq_deg, lat_heeq_deg, iters)`` at arrival."""
    t_arr_s = 0.0
    dist_km, lon_deg, lat_deg = target_state_heeq(
        target_body, t_ref, ephemeris_dir, ephemeris_file, observer_track=observer_track
    )
    for it in range(1, max_iters + 1):
        t_new_s = float(arrival_time_s(v0_kms, priors.w_mean, priors.gamma_low, dist_km, r0=r0_km))
        t_arr_dt = t_ref + timedelta(seconds=t_new_s)
        dist_km, lon_deg, lat_deg = target_state_heeq(
            target_body, t_arr_dt, ephemeris_dir, ephemeris_file, observer_track=observer_track
        )
        if abs(t_new_s - t_arr_s) < tol_s:
            return dist_km, lon_deg, lat_deg, it
        t_arr_s = t_new_s
    return dist_km, lon_deg, lat_deg, max_iters


def _angular_separation_deg(
    lon1_deg: np.ndarray | float,
    lat1_deg: np.ndarray | float,
    lon2_deg: float,
    lat2_deg: float,
) -> np.ndarray:
    l1 = np.radians(lon1_deg)
    b1 = np.radians(lat1_deg)
    l2 = math.radians(lon2_deg)
    b2 = math.radians(lat2_deg)
    cos_psi = np.sin(b1) * math.sin(b2) + np.cos(b1) * math.cos(b2) * np.cos(l1 - l2)
    return np.degrees(np.arccos(np.clip(cos_psi, -1.0, 1.0)))


def _compute_quantiles(
    t_ref: datetime,
    arrival_hours: np.ndarray,
    arrival_speed_kms: np.ndarray,
    hit_mask: np.ndarray,
) -> tuple[TimeQuantiles | None, Quantiles | None]:
    if not np.any(hit_mask):
        return None, None
    h_hits = arrival_hours[hit_mask]
    v_hits = arrival_speed_kms[hit_mask]
    q_h = np.quantile(h_hits, [0.05, 0.25, 0.50, 0.75, 0.95])
    q_v = np.quantile(v_hits, [0.05, 0.25, 0.50, 0.75, 0.95])
    t_q = TimeQuantiles(
        p05=t_ref + timedelta(hours=float(q_h[0])),
        p25=t_ref + timedelta(hours=float(q_h[1])),
        p50=t_ref + timedelta(hours=float(q_h[2])),
        p75=t_ref + timedelta(hours=float(q_h[3])),
        p95=t_ref + timedelta(hours=float(q_h[4])),
    )
    v_q = Quantiles(
        p05=float(q_v[0]),
        p25=float(q_v[1]),
        p50=float(q_v[2]),
        p75=float(q_v[3]),
        p95=float(q_v[4]),
    )
    return t_q, v_q


def _safe_filename(stem: str) -> str:
    return stem.replace(":", "-").replace("/", "_")


def _save_ensemble_arrays(
    ensemble_id: str,
    out_dir: Path,
    seed: int,
    thinned_count: int,
    arrays: dict[str, np.ndarray],
) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = _safe_filename(ensemble_id)
    full_path = out_dir / f"{safe_stem}.npz"
    np.savez_compressed(full_path, seed=np.array([seed]), **arrays)

    n = len(arrays["arrival_hours"])
    k = min(thinned_count, n)
    idx = np.linspace(0, n - 1, k, dtype=int)
    thinned_path = out_dir / f"{safe_stem}_thinned.npz"
    np.savez_compressed(
        thinned_path,
        arrival_hours=arrays["arrival_hours"][idx],
        cme_lon_deg=arrays["cme_lon_deg"][idx],
        cme_lat_deg=arrays["cme_lat_deg"][idx],
        is_hit=arrays["is_hit"][idx],
        is_flank=arrays["is_flank"][idx],
    )
    return full_path, thinned_path


def _resolve_target_and_track(
    target: str,
    cfg: EnsembleConfig,
    observer_track: ObserverTrack | None,
) -> tuple[str, ObserverTrack | None]:
    if observer_track is not None:
        return target.strip().lower(), observer_track
    norm_tracks = {k.strip().lower(): v for k, v in cfg.observer_tracks.items()}
    key = target.strip().lower()
    if key in norm_tracks:
        return key, norm_tracks[key]
    return resolve_target_body(target), None


def run_cme_ensemble(
    analysis: CMEAnalysis,
    target: str,
    as_of: datetime,
    n: int = 5000,
    seed: int = 0,
    config: EnsembleConfig | None = None,
    ensemble_id: str | None = None,
    observer_track: ObserverTrack | None = None,
) -> tuple[EnsembleSummary, dict[str, np.ndarray]]:
    """Propagate a 5,000-member DBM ensemble for ``analysis`` toward ``target``."""
    cfg = config or EnsembleConfig()
    cutoff = _require_utc(as_of)
    if analysis.submission_time is None or analysis.submission_time > cutoff:
        raise ValueError("CMEAnalysis is not published at or before as_of.")
    if analysis.time21_5 is None or analysis.speed is None:
        raise ValueError("CMEAnalysis must have non-null time21_5 and speed.")
    if analysis.longitude is None or analysis.latitude is None or analysis.half_angle is None:
        raise ValueError("CMEAnalysis must have non-null longitude, latitude, and half_angle.")

    target_body, track = _resolve_target_and_track(target, cfg, observer_track)
    t_ref = _require_utc(analysis.time21_5)
    dist_km, targ_lon_deg, targ_lat_deg, _ = solve_target_arrival_geometry(
        target_body=target_body,
        t_ref=t_ref,
        v0_kms=analysis.speed,
        priors=cfg.priors,
        r0_km=cfg.r0_km,
        ephemeris_dir=cfg.ephemeris_dir,
        ephemeris_file=cfg.ephemeris_file,
        observer_track=track,
    )

    v0, w, gamma = sample_members(analysis.speed, n=n, seed=seed, priors=cfg.priors)
    rng = np.random.default_rng(seed + 1)
    cme_lon = rng.normal(analysis.longitude, cfg.sigma_lon_deg, n)
    cme_lat = np.clip(rng.normal(analysis.latitude, cfg.sigma_lat_deg, n), -90.0, 90.0)
    half_angle = np.clip(rng.normal(analysis.half_angle, cfg.sigma_half_angle_deg, n), 5.0, 90.0)

    psi = _angular_separation_deg(cme_lon, cme_lat, targ_lon_deg, targ_lat_deg)
    is_hit = psi <= half_angle
    is_flank = (~is_hit) & (psi <= half_angle + cfg.flank_margin_deg)

    t_s = arrival_time_s(v0, w, gamma, dist_km, r0=cfg.r0_km)
    arrival_h = t_s / 3600.0
    arrival_v = speed_kms(t_s, v0, w, gamma)

    hit_prob = float(np.mean(is_hit))
    flank_prob = float(np.mean(is_flank))
    t_q, v_q = _compute_quantiles(t_ref, arrival_h, arrival_v, is_hit)

    cme_id = analysis.associated_cme_id or "unknown-cme"
    eid = ensemble_id or f"{cme_id}_{target_body.replace(' ', '_')}_s{seed}"
    arrays = {
        "arrival_hours": arrival_h,
        "arrival_speed_kms": arrival_v,
        "v0": v0,
        "w": w,
        "gamma": gamma,
        "cme_lon_deg": cme_lon,
        "cme_lat_deg": cme_lat,
        "half_angle_deg": half_angle,
        "psi_deg": psi,
        "is_hit": is_hit,
        "is_flank": is_flank,
        "target_distance_km": np.array([dist_km]),
    }
    _, thinned_path = _save_ensemble_arrays(eid, cfg.out_dir, seed, cfg.thinned_count, arrays)

    summary = EnsembleSummary(
        ensemble_id=eid,
        cme_id=cme_id,
        target=target,
        as_of=cutoff,
        n=n,
        seed=seed,
        hit_prob=hit_prob,
        flank_prob=flank_prob,
        quantiles_arrival=t_q,
        quantiles_speed_kms=v_q,
        ess=None,
        thinned_points_ref=str(thinned_path),
        prior_ref=None,
        config_version=cfg.config_version,
    )
    return summary, arrays


def assimilate_shock(
    prior_summary: EnsembleSummary,
    prior_arrays: dict[str, np.ndarray],
    analysis: CMEAnalysis,
    ips: IPS,
    as_of: datetime,
    obs_mode: ObsMode = "published",
    seed: int = 0,
    config: EnsembleConfig | None = None,
    observer_track: ObserverTrack | None = None,
) -> tuple[EnsembleSummary, AssimilationOutcome]:
    """Assimilate an observed IPS shock into a prior ensemble and produce posterior ``EnsembleSummary``."""
    cfg = config or EnsembleConfig()
    cutoff = _require_utc(as_of)
    if analysis.time21_5 is None:
        raise ValueError("CMEAnalysis must have non-null time21_5.")
    t_ref = _require_utc(analysis.time21_5)

    obs_gate = ips.submission_time if obs_mode == "published" else ips.event_time
    if obs_gate is None or obs_gate > cutoff:
        raise ValueError(
            f"IPS {ips.activity_id} is not usable at as_of={cutoff.isoformat()} under obs_mode={obs_mode!r}."
        )

    loc = (ips.location or "").strip().lower()
    norm_tracks = {k.strip().lower(): v for k, v in cfg.observer_tracks.items()}
    track = observer_track or norm_tracks.get(loc)
    d_obs_km, _, _ = target_state_heeq(
        loc, ips.event_time, cfg.ephemeris_dir, cfg.ephemeris_file, observer_track=track
    )
    obs_h = (ips.event_time - t_ref).total_seconds() / 3600.0

    v0 = prior_arrays["v0"]
    w = prior_arrays["w"]
    gamma = prior_arrays["gamma"]
    pred_obs_h = arrival_time_s(v0, w, gamma, d_obs_km, r0=cfg.r0_km) / 3600.0

    outcome = reweight_and_resample(
        predicted_arrival_h=pred_obs_h,
        observed_arrival_h=obs_h,
        sigma_h=cfg.obs_sigma_h,
        seed=seed,
        min_ess=cfg.min_ess,
        resample_ratio=cfg.resample_ratio,
    )

    if outcome.resampled_indices is not None:
        idx = outcome.resampled_indices
        v0_post, w_post, gamma_post = regularize_parameters(
            v0[idx],
            w[idx],
            gamma[idx],
            seed=seed + 2,
            jitter_frac=cfg.jitter_frac,
            w_min=cfg.priors.w_min,
            w_max=cfg.priors.w_max,
        )
        n_unique = count_unique_members(v0_post, w_post, gamma_post)
        outcome = AssimilationOutcome(
            weights=outcome.weights,
            ess=outcome.ess,
            ess_before=outcome.ess_before,
            ess_after=outcome.ess_after,
            n_unique_members=n_unique,
            resampled_indices=outcome.resampled_indices,
            ess_collapsed=outcome.ess_collapsed,
        )
        is_hit = prior_arrays["is_hit"][idx]
        is_flank = prior_arrays["is_flank"][idx]
        cme_lon = prior_arrays["cme_lon_deg"][idx]
        cme_lat = prior_arrays["cme_lat_deg"][idx]
    else:
        v0_post, w_post, gamma_post = v0, w, gamma
        is_hit = prior_arrays["is_hit"]
        is_flank = prior_arrays["is_flank"]
        cme_lon = prior_arrays["cme_lon_deg"]
        cme_lat = prior_arrays["cme_lat_deg"]

    d_target_km = float(prior_arrays["target_distance_km"][0])
    t_s = arrival_time_s(v0_post, w_post, gamma_post, d_target_km, r0=cfg.r0_km)
    arrival_h = t_s / 3600.0
    arrival_v = speed_kms(t_s, v0_post, w_post, gamma_post)

    hit_prob = float(np.mean(is_hit))
    flank_prob = float(np.mean(is_flank))
    t_q, v_q = _compute_quantiles(t_ref, arrival_h, arrival_v, is_hit)

    post_id = f"{prior_summary.ensemble_id}_post"
    _, thinned_path = _save_ensemble_arrays(
        post_id,
        cfg.out_dir,
        seed,
        cfg.thinned_count,
        {
            "arrival_hours": arrival_h,
            "arrival_speed_kms": arrival_v,
            "v0": v0_post,
            "w": w_post,
            "gamma": gamma_post,
            "cme_lon_deg": cme_lon,
            "cme_lat_deg": cme_lat,
            "is_hit": is_hit,
            "is_flank": is_flank,
        },
    )

    posterior = EnsembleSummary(
        ensemble_id=post_id,
        cme_id=prior_summary.cme_id,
        target=prior_summary.target,
        as_of=cutoff,
        n=prior_summary.n,
        seed=seed,
        hit_prob=hit_prob,
        flank_prob=flank_prob,
        quantiles_arrival=t_q,
        quantiles_speed_kms=v_q,
        ess=outcome.ess_before,
        thinned_points_ref=str(thinned_path),
        prior_ref=prior_summary.ensemble_id,
        config_version=cfg.config_version,
    )
    return posterior, outcome
