"""Hourly link-risk fusion engine R = 1 - prod(1 - k_i * p_i). OWNER: Person A."""
from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from core.contracts import EnsembleSummary, GeometrySeries, RiskSeries
from core.ingestion.normalize import CMEAnalysis
from core.physics.dbm import AU_KM, DEFAULT_R0_KM, arrival_time_s, position_km, speed_kms

DEFAULT_RISK_CONFIG_PATH = Path("config/risk_weights_v0.json")
_OBLIQUITY_RAD = math.radians(23.4392911)
_COS_OBL = math.cos(_OBLIQUITY_RAD)
_SIN_OBL = math.sin(_OBLIQUITY_RAD)


@dataclass(frozen=True)
class RiskConfig:
    config_version: str = "risk-v0"
    k_geom: float = 0.85
    k_los_cme: float = 0.50
    k_local: float = 0.70
    k_ground: float = 0.40
    sep_clear_deg: float = 5.0
    sep_severe_deg: float = 2.0
    sep_severe_risk: float = 0.5
    los_cme_sep_threshold_deg: float = 15.0
    los_cme_sample_points: int = 20
    disturbance_duration_h: float = 24.0
    ground_speed_min_kms: float = 300.0
    ground_speed_ref_kms: float = 1000.0
    ground_severity_min: float = 0.1
    p_hit_floor: float = 0.5
    default_bandwidth_mb_per_h: float = 50.0

    @classmethod
    def from_json(cls, path: Path = DEFAULT_RISK_CONFIG_PATH) -> "RiskConfig":
        data = json.loads(path.read_text(encoding="utf-8"))
        k = data["k_weights"]
        pg = data["p_geom"]
        return cls(
            config_version=str(data["config_version"]),
            k_geom=float(k["geom"]),
            k_los_cme=float(k["los_cme"]),
            k_local=float(k["local"]),
            k_ground=float(k["ground"]),
            sep_clear_deg=float(pg["sep_clear_deg"]),
            sep_severe_deg=float(pg["sep_severe_deg"]),
            sep_severe_risk=float(pg["severe_risk"]),
            los_cme_sep_threshold_deg=float(data["los_cme_sep_threshold_deg"]),
            los_cme_sample_points=int(data["los_cme_sample_points"]),
            disturbance_duration_h=float(data["disturbance_duration_h"]),
            ground_speed_min_kms=float(data["ground_speed_min_kms"]),
            ground_speed_ref_kms=float(data["ground_speed_ref_kms"]),
            ground_severity_min=float(data["ground_severity_min"]),
            p_hit_floor=float(data["p_hit_floor"]),
            default_bandwidth_mb_per_h=float(data["default_bandwidth_mb_per_h"]),
        )


@dataclass(frozen=True)
class EnsembleRiskInput:
    summary: EnsembleSummary
    arrays: dict[str, np.ndarray] | Path
    analysis: CMEAnalysis | None = None
    r0_km: float = DEFAULT_R0_KM


@dataclass(frozen=True)
class HitFloorDiagnostic:
    cme_id: str
    ensemble_hit_prob: float
    effective_hit_prob: float
    floor_applied: bool


def _require_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("datetime must be timezone-aware (UTC). Naive datetimes are rejected.")
    return dt.astimezone(timezone.utc)


def _icrf_to_ecliptic(xyz: np.ndarray) -> np.ndarray:
    x, y, z = xyz[..., 0], xyz[..., 1], xyz[..., 2]
    return np.stack([x, y * _COS_OBL + z * _SIN_OBL, -y * _SIN_OBL + z * _COS_OBL], axis=-1)


def _p_geom_from_sep(sep_deg: float, occluded: bool, cfg: RiskConfig) -> float:
    if occluded:
        return 1.0
    if sep_deg >= cfg.sep_clear_deg:
        return 0.0
    if sep_deg >= cfg.sep_severe_deg:
        frac = (cfg.sep_clear_deg - sep_deg) / max(cfg.sep_clear_deg - cfg.sep_severe_deg, 1e-9)
        return float(np.clip(frac * cfg.sep_severe_risk, 0.0, 1.0))
    frac = (cfg.sep_severe_deg - sep_deg) / max(cfg.sep_severe_deg, 1e-9)
    return float(np.clip(cfg.sep_severe_risk + frac * (1.0 - cfg.sep_severe_risk), 0.0, 1.0))


def _load_arrays(arrays_or_path: dict[str, np.ndarray] | Path) -> dict[str, np.ndarray]:
    if isinstance(arrays_or_path, Path):
        with np.load(arrays_or_path) as data:
            return {k: np.array(data[k]) for k in data.files}
    return arrays_or_path


def _target_body_key(mission_id: str, geometry: GeometrySeries) -> str:
    m = mission_id.strip().lower()
    for body in ("mars", "moon", "earth", "sun"):
        if body in m and body in geometry.positions_au:
            return body
    return "mars" if "mars" in geometry.positions_au else "earth"


def _effective_hit_prob(
    summary: EnsembleSummary,
    analysis: CMEAnalysis | None,
    cfg: RiskConfig,
) -> HitFloorDiagnostic:
    has_earth_enlil = bool(
        analysis is not None and any(e.is_earth_associated is True for e in analysis.enlil_list)
    )
    if has_earth_enlil and summary.hit_prob < cfg.p_hit_floor:
        return HitFloorDiagnostic(
            cme_id=summary.cme_id,
            ensemble_hit_prob=summary.hit_prob,
            effective_hit_prob=cfg.p_hit_floor,
            floor_applied=True,
        )
    return HitFloorDiagnostic(
        cme_id=summary.cme_id,
        ensemble_hit_prob=summary.hit_prob,
        effective_hit_prob=summary.hit_prob,
        floor_applied=False,
    )


def _enlil_duration_h(analysis: CMEAnalysis | None, cfg: RiskConfig) -> float:
    if analysis is not None:
        durs = [
            float(e.estimated_duration)
            for e in analysis.enlil_list
            if e.estimated_duration is not None and e.estimated_duration > 0
        ]
        if durs:
            return durs[-1]
    return cfg.disturbance_duration_h


def _hourly_grid(geometry: GeometrySeries) -> tuple[list[datetime], list[list[int]]]:
    if not geometry.timestamps:
        return [], []
    t0 = geometry.timestamps[0].replace(minute=0, second=0, microsecond=0)
    t_end = geometry.timestamps[-1]
    hours: list[datetime] = []
    cur = t0
    while cur <= t_end:
        hours.append(cur)
        cur += timedelta(hours=1)
    buckets: list[list[int]] = [[] for _ in hours]
    for idx, ts in enumerate(geometry.timestamps):
        b = int((ts - t0).total_seconds() // 3600)
        if 0 <= b < len(buckets):
            buckets[b].append(idx)
    return hours, buckets


def compute_hourly_risk(
    geometry: GeometrySeries,
    as_of: datetime,
    ensembles: list[EnsembleRiskInput] = (),
    config: RiskConfig | None = None,
) -> tuple[RiskSeries, list[HitFloorDiagnostic]]:
    """Compute hourly ``RiskSeries`` from ``GeometrySeries`` and optional CME ensembles."""
    cfg = config or (
        RiskConfig.from_json(DEFAULT_RISK_CONFIG_PATH) if DEFAULT_RISK_CONFIG_PATH.exists() else RiskConfig()
    )
    cutoff = _require_utc(as_of)
    hours, buckets = _hourly_grid(geometry)
    n_h = len(hours)
    target_key = _target_body_key(geometry.mission_id, geometry)

    p_geom = np.zeros(n_h, dtype=float)
    sep_hourly = np.full(n_h, 180.0, dtype=float)
    r_earth_icrf = np.zeros((n_h, 3), dtype=float)
    r_probe_icrf = np.zeros((n_h, 3), dtype=float)

    for h_idx, idxs in enumerate(buckets):
        if not idxs:
            continue
        sep_hourly[h_idx] = min(geometry.sep_angle_deg[i] for i in idxs)
        occ = any(geometry.occluded[i] for i in idxs)
        p_geom[h_idx] = 0.0 if target_key == "earth" else _p_geom_from_sep(sep_hourly[h_idx], occ, cfg)
        i0 = idxs[0]
        if "earth" in geometry.positions_au:
            r_earth_icrf[h_idx] = geometry.positions_au["earth"][i0]
        r_probe_icrf[h_idx] = geometry.positions_au[target_key][i0]

    r_earth_ecl = _icrf_to_ecliptic(r_earth_icrf)
    r_probe_ecl = _icrf_to_ecliptic(r_probe_icrf)

    p_los_cme = np.zeros(n_h, dtype=float)
    p_local = np.zeros(n_h, dtype=float)
    p_ground = np.zeros(n_h, dtype=float)
    diagnostics: list[HitFloorDiagnostic] = []

    for ens_in in ensembles:
        if _require_utc(ens_in.summary.as_of) > cutoff:
            raise ValueError(f"Ensemble {ens_in.summary.ensemble_id} has as_of > query as_of.")
        diag = _effective_hit_prob(ens_in.summary, ens_in.analysis, cfg)
        diagnostics.append(diag)

        arrays = _load_arrays(ens_in.arrays)
        v0 = arrays["v0"]
        w = arrays["w"]
        gamma = arrays["gamma"]
        arr_h = arrays["arrival_hours"]
        is_hit = arrays["is_hit"].astype(bool)
        cme_lon = arrays["cme_lon_deg"]
        cme_lat = arrays["cme_lat_deg"]
        default_ha = float(ens_in.analysis.half_angle) if ens_in.analysis and ens_in.analysis.half_angle else 30.0
        half_angle = arrays["half_angle_deg"] if "half_angle_deg" in arrays else np.full(len(v0), default_ha)

        t_ref = (
            _require_utc(ens_in.analysis.time21_5)
            if ens_in.analysis is not None and ens_in.analysis.time21_5 is not None
            else (
                _require_utc(ens_in.summary.quantiles_arrival.p50)
                - timedelta(hours=float(np.median(arr_h[is_hit])))
                if ens_in.summary.quantiles_arrival is not None
                else cutoff
            )
        )
        dur_h = _enlil_duration_h(ens_in.analysis, cfg)
        hit_scale = (
            diag.effective_hit_prob / ens_in.summary.hit_prob
            if ens_in.summary.hit_prob > 0.0
            else 0.0
        )

        # Earth arrival hours/speeds for p_ground
        t_earth_s = arrival_time_s(v0, w, gamma, AU_KM, r0=ens_in.r0_km)
        earth_arr_h = t_earth_s / 3600.0
        earth_arr_v = speed_kms(t_earth_s, v0, w, gamma)
        earth_sev = np.clip(
            (earth_arr_v - cfg.ground_speed_min_kms)
            / max(cfg.ground_speed_ref_kms - cfg.ground_speed_min_kms, 1e-9),
            cfg.ground_severity_min,
            1.0,
        )

        cme_los = np.zeros(n_h, dtype=float)
        cme_loc = np.zeros(n_h, dtype=float)
        cme_gnd = np.zeros(n_h, dtype=float)

        s_grid = np.linspace(0.05, 0.95, cfg.los_cme_sample_points)
        l_cme = np.radians(cme_lon)[:, None]
        b_cme = np.radians(cme_lat)[:, None]
        ha = half_angle[:, None]

        for h_idx, h_dt in enumerate(hours):
            dt_h = (h_dt - t_ref).total_seconds() / 3600.0
            if dt_h < 0.0:
                continue

            # p_local
            active_loc = (arr_h <= dt_h) & (dt_h <= arr_h + dur_h)
            if np.any(is_hit):
                cme_loc[h_idx] = min(1.0, float(np.mean(is_hit & active_loc)) * hit_scale)
            elif diag.effective_hit_prob > 0.0:
                cme_loc[h_idx] = min(1.0, diag.effective_hit_prob * float(np.mean(active_loc)))

            # p_ground (Earth disturbance)
            active_gnd = (earth_arr_h <= dt_h) & (dt_h <= earth_arr_h + dur_h)
            cme_gnd[h_idx] = float(np.mean(np.where(active_gnd, earth_sev, 0.0)))

            # p_los_cme (only when SEP < threshold and probe != earth)
            if target_key != "earth" and sep_hourly[h_idx] < cfg.los_cme_sep_threshold_deg:
                re = r_earth_ecl[h_idx]
                rp = r_probe_ecl[h_idx]
                pts = re[None, :] + s_grid[:, None] * (rp - re)[None, :]  # (S, 3)
                r_pt_km = np.linalg.norm(pts, axis=1) * AU_KM
                lon_e = math.atan2(re[1], re[0])
                lon_pts = np.arctan2(pts[:, 1], pts[:, 0]) - lon_e
                lat_pts = np.arcsin(np.clip(pts[:, 2] / np.maximum(np.linalg.norm(pts, axis=1), 1e-12), -1.0, 1.0))

                r_front_km = position_km(dt_h * 3600.0, v0, w, gamma, r0=ens_in.r0_km)
                r_back_km = (
                    position_km((dt_h - dur_h) * 3600.0, v0, w, gamma, r0=ens_in.r0_km)
                    if dt_h > dur_h
                    else np.full_like(r_front_km, ens_in.r0_km)
                )
                cos_psi = (
                    np.sin(b_cme) * np.sin(lat_pts)[None, :]
                    + np.cos(b_cme) * np.cos(lat_pts)[None, :] * np.cos(l_cme - lon_pts[None, :])
                )
                psi_deg = np.degrees(np.arccos(np.clip(cos_psi, -1.0, 1.0)))
                inside = (
                    (r_back_km[:, None] <= r_pt_km[None, :])
                    & (r_pt_km[None, :] <= r_front_km[:, None])
                    & (psi_deg <= ha)
                )
                cme_los[h_idx] = float(np.mean(np.any(inside, axis=1)))

        p_los_cme = 1.0 - (1.0 - p_los_cme) * (1.0 - cme_los)
        p_local = 1.0 - (1.0 - p_local) * (1.0 - cme_loc)
        p_ground = 1.0 - (1.0 - p_ground) * (1.0 - cme_gnd)

    r_total = (
        1.0
        - (1.0 - cfg.k_geom * p_geom)
        * (1.0 - cfg.k_los_cme * p_los_cme)
        * (1.0 - cfg.k_local * p_local)
        * (1.0 - cfg.k_ground * p_ground)
    )
    r_total = np.clip(r_total, 0.0, 1.0)

    series = RiskSeries(
        mission_id=geometry.mission_id,
        as_of=cutoff,
        config_version=cfg.config_version,
        hours=hours,
        r_total=[float(x) for x in r_total],
        p_geom=[float(x) for x in np.clip(p_geom, 0.0, 1.0)],
        p_los_cme=[float(x) for x in np.clip(p_los_cme, 0.0, 1.0)],
        p_local=[float(x) for x in np.clip(p_local, 0.0, 1.0)],
        p_ground=[float(x) for x in np.clip(p_ground, 0.0, 1.0)],
        r_total_p05=None,
        r_total_p95=None,
    )
    return series, diagnostics


@dataclass(frozen=True)
class RiskAudit:
    risk: RiskSeries
    diagnostics: list[HitFloorDiagnostic] = field(default_factory=list)
