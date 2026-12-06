"""TRAIN-only DBM prior calibration and CRPS/PIT/coverage evaluation. OWNER: Person A.

Strictly reads only the TRAIN split (2022-01-01..2023-12-31) through ``core.ingestion.loader``
with ``allow_non_train=False``. The 2024 test split and 2025 holdout split are never touched.

Forecast time definition:
    ``T_f`` for each CME is the ``submission_time`` of the FIRST usable ``CMEAnalysis``
    (earliest ``submission_time`` with non-null ``time21_5``, ``speed``, ``longitude``,
    ``latitude``, ``half_angle``). Both the ensemble and the DONKI ENLIL baseline are
    evaluated strictly at ``as_of = T_f``.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
from scipy.optimize import minimize

from core.ingestion.loader import load_dataset
from core.ingestion.normalize import CMEAnalysis
from core.physics.dbm import Priors, arrival_time_s, sample_members
from core.physics.ensemble import (
    EnsembleConfig,
    _angular_separation_deg,
    dedupe_analyses,
    solve_target_arrival_geometry,
)
from core.physics.matching import match_cmes_and_shocks

TRAIN_AS_OF = datetime(2023, 12, 31, 23, 59, 59, tzinfo=timezone.utc)


def crps_empirical(samples: np.ndarray, obs: float) -> float:
    """Compute empirical CRPS(F_ens, obs) in O(M log M) via sorted samples."""
    x = np.sort(np.asarray(samples, dtype=float))
    m = len(x)
    if m == 0:
        raise ValueError("samples must be non-empty")
    if m == 1:
        return float(abs(x[0] - obs))
    term1 = float(np.mean(np.abs(x - obs)))
    idx = np.arange(m, dtype=float)
    term2 = float(np.sum((2.0 * idx - m + 1.0) * x) / (m * m))
    return max(0.0, term1 - term2)


def pit_histogram(pits: list[float], bins: int = 10) -> list[int]:
    """Bin PIT values in [0, 1] into ``bins`` equal-width histogram counts."""
    if not pits:
        return [0] * bins
    counts, _ = np.histogram(np.clip(pits, 0.0, 1.0), bins=np.linspace(0.0, 1.0, bins + 1))
    return [int(c) for c in counts]


def bootstrap_ci(
    values: list[float],
    stat_fn: Any = np.mean,
    seed: int = 0,
    n_boot: int = 1000,
) -> tuple[float, float, float]:
    """Return ``(point_estimate, ci_2_5, ci_97_5)`` via deterministic bootstrap."""
    arr = np.asarray(values, dtype=float)
    if len(arr) == 0:
        return float("nan"), float("nan"), float("nan")
    est = float(stat_fn(arr))
    if len(arr) == 1:
        return est, est, est
    rng = np.random.default_rng(seed)
    idx = rng.integers(0, len(arr), size=(n_boot, len(arr)))
    boot_stats = np.asarray([float(stat_fn(arr[row])) for row in idx], dtype=float)
    lo, hi = np.quantile(boot_stats, [0.025, 0.975])
    return est, float(lo), float(hi)


@dataclass(frozen=True)
class CalibrationEvent:
    cme_id: str
    year: int
    forecast_time: datetime
    analysis: CMEAnalysis
    obs_arrival_time: datetime | None
    enlil_arrival_time: datetime | None
    target_distance_km: float
    target_lon_deg: float
    target_lat_deg: float


@dataclass(frozen=True)
class EvalMetrics:
    n_events: int
    n_hit_forecasts: int
    mae_h: tuple[float, float, float]
    median_ae_h: tuple[float, float, float]
    crps_h: tuple[float, float, float]
    cov_50: tuple[float, float, float]
    cov_90: tuple[float, float, float]
    mean_width_h: tuple[float, float, float]
    pit_counts: list[int]
    brier_score: tuple[float, float, float] | None


@dataclass(frozen=True)
class EnlilMetrics:
    n_events: int
    n_excluded_no_enlil: int
    mae_h: tuple[float, float, float]
    median_ae_h: tuple[float, float, float]
    crps_h: tuple[float, float, float]


def _is_usable_analysis(a: CMEAnalysis) -> bool:
    return (
        a.submission_time is not None
        and a.time21_5 is not None
        and a.speed is not None
        and a.longitude is not None
        and a.latitude is not None
        and a.half_angle is not None
    )


def _latest_enlil_at_tf(analyses: list[CMEAnalysis], t_f: datetime) -> datetime | None:
    candidates: list[tuple[datetime, datetime]] = []
    for a in analyses:
        if a.submission_time is None or a.submission_time > t_f:
            continue
        for e in a.enlil_list:
            if (
                e.model_completion_time is not None
                and e.model_completion_time <= t_f
                and e.estimated_shock_arrival_time is not None
            ):
                candidates.append((e.model_completion_time, e.estimated_shock_arrival_time))
    if not candidates:
        return None
    candidates.sort(key=lambda x: x[0])
    return candidates[-1][1]


def load_train_calibration_events(
    snapshot_dir: Path = Path("data/snapshots/full"),
    snapshot_filename: str = "donki_snapshot.json",
    config: EnsembleConfig | None = None,
) -> tuple[list[CalibrationEvent], list[CalibrationEvent]]:
    """Load 2022-2023 Earth-matched events and 2023 non-hit ENLIL negatives via the split guard."""
    cfg = config or EnsembleConfig()
    ds = load_dataset(
        as_of=TRAIN_AS_OF,
        snapshot_dir=snapshot_dir,
        snapshot_filename=snapshot_filename,
        offline=True,
        allow_non_train=False,
    )
    deduped = dedupe_analyses(ds.cme_analyses or [], as_of=TRAIN_AS_OF)
    by_cme: dict[str, list[CMEAnalysis]] = {}
    for d in deduped:
        if d.analysis.associated_cme_id:
            by_cme.setdefault(d.analysis.associated_cme_id, []).append(d.analysis)

    rep = match_cmes_and_shocks(ds.cmes or [], ds.ips or [])
    matched_earth_cmes = {m.cme_id: m for m in rep.matches if m.location.lower() == "earth"}
    any_earth_ips_cmes = {
        cid
        for s in (ds.ips or [])
        if (s.location or "").strip().lower() == "earth"
        for cid in s.linked_events
    }

    pos_events: list[CalibrationEvent] = []
    for cid, m in sorted(matched_earth_cmes.items()):
        usable = sorted(
            [a for a in by_cme.get(cid, []) if _is_usable_analysis(a)],
            key=lambda a: a.submission_time,  # type: ignore[arg-type]
        )
        if not usable:
            continue
        first = usable[0]
        t_f = first.submission_time
        assert t_f is not None and first.time21_5 is not None and first.speed is not None
        enlil_arr = _latest_enlil_at_tf(by_cme.get(cid, []), t_f)
        dist_km, lon_deg, lat_deg, _ = solve_target_arrival_geometry(
            "earth",
            first.time21_5,
            first.speed,
            cfg.priors,
            cfg.r0_km,
            cfg.ephemeris_dir,
            cfg.ephemeris_file,
        )
        pos_events.append(
            CalibrationEvent(
                cme_id=cid,
                year=m.ips.event_time.year,
                forecast_time=t_f,
                analysis=first,
                obs_arrival_time=m.ips.event_time,
                enlil_arrival_time=enlil_arr,
                target_distance_km=dist_km,
                target_lon_deg=lon_deg,
                target_lat_deg=lat_deg,
            )
        )

    # Non-hit negatives in 2023: CMEs with an ENLIL Earth estimate at T_f but no Earth shock
    neg_events_2023: list[CalibrationEvent] = []
    for cme in ds.cmes or []:
        cid = cme.activity_id
        if cme.start_time.year != 2023 or cid in any_earth_ips_cmes:
            continue
        usable = sorted(
            [a for a in by_cme.get(cid, []) if _is_usable_analysis(a)],
            key=lambda a: a.submission_time,  # type: ignore[arg-type]
        )
        if not usable:
            continue
        first = usable[0]
        t_f = first.submission_time
        assert t_f is not None and first.time21_5 is not None and first.speed is not None
        enlil_arr = _latest_enlil_at_tf(by_cme.get(cid, []), t_f)
        if enlil_arr is None:
            continue
        dist_km, lon_deg, lat_deg, _ = solve_target_arrival_geometry(
            "earth",
            first.time21_5,
            first.speed,
            cfg.priors,
            cfg.r0_km,
            cfg.ephemeris_dir,
            cfg.ephemeris_file,
        )
        neg_events_2023.append(
            CalibrationEvent(
                cme_id=cid,
                year=2023,
                forecast_time=t_f,
                analysis=first,
                obs_arrival_time=None,
                enlil_arrival_time=enlil_arr,
                target_distance_km=dist_km,
                target_lon_deg=lon_deg,
                target_lat_deg=lat_deg,
            )
        )

    return pos_events, neg_events_2023


def _simulate_event_hours(
    ev: CalibrationEvent,
    cfg: EnsembleConfig,
    n_members: int,
    seed: int,
) -> tuple[np.ndarray, float]:
    a = ev.analysis
    assert a.speed is not None and a.longitude is not None and a.latitude is not None and a.half_angle is not None
    v0, w, gamma = sample_members(a.speed, n=n_members, seed=seed, priors=cfg.priors)
    rng = np.random.default_rng(seed + 10_000)
    cme_lon = rng.normal(a.longitude, cfg.sigma_lon_deg, n_members)
    cme_lat = np.clip(rng.normal(a.latitude, cfg.sigma_lat_deg, n_members), -90.0, 90.0)
    half_angle = np.clip(rng.normal(a.half_angle, cfg.sigma_half_angle_deg, n_members), 5.0, 90.0)

    psi = _angular_separation_deg(cme_lon, cme_lat, ev.target_lon_deg, ev.target_lat_deg)
    is_hit = psi <= half_angle
    hit_prob = float(np.mean(is_hit))

    t_h = arrival_time_s(v0, w, gamma, ev.target_distance_km, r0=cfg.r0_km) / 3600.0
    hits_h = t_h[is_hit] if np.any(is_hit) else t_h
    return hits_h, hit_prob


def evaluate_ensemble(
    events: list[CalibrationEvent],
    cfg: EnsembleConfig,
    non_hit_events: list[CalibrationEvent] = (),
    n_members: int = 5000,
    seed: int = 0,
    spread_inflation_k: float = 1.0,
) -> EvalMetrics:
    """Evaluate arrival metrics and hit-probability Brier score on ``events``."""
    abs_errs: list[float] = []
    crps_vals: list[float] = []
    cov_50_vals: list[float] = []
    cov_90_vals: list[float] = []
    widths: list[float] = []
    pits: list[float] = []
    brier_vals: list[float] = []
    n_hit_forecasts = 0

    for idx, ev in enumerate(events):
        assert ev.obs_arrival_time is not None and ev.analysis.time21_5 is not None
        obs_h = (ev.obs_arrival_time - ev.analysis.time21_5).total_seconds() / 3600.0
        samples_h, hit_prob = _simulate_event_hours(ev, cfg, n_members=n_members, seed=seed + idx * 17)
        samples_h = apply_spread_inflation(samples_h, spread_inflation_k)
        brier_vals.append((hit_prob - 1.0) ** 2)
        if hit_prob > 0.0:
            n_hit_forecasts += 1
        q = np.quantile(samples_h, [0.05, 0.25, 0.50, 0.75, 0.95])
        abs_errs.append(abs(float(q[2]) - obs_h))
        crps_vals.append(crps_empirical(samples_h, obs_h))
        cov_50_vals.append(1.0 if q[1] <= obs_h <= q[3] else 0.0)
        cov_90_vals.append(1.0 if q[0] <= obs_h <= q[4] else 0.0)
        widths.append(float(q[4] - q[0]))
        pits.append(float(np.mean(samples_h <= obs_h)))

    for idx, ev in enumerate(non_hit_events):
        _, hit_prob = _simulate_event_hours(
            ev, cfg, n_members=n_members, seed=seed + (len(events) + idx) * 17
        )
        brier_vals.append((hit_prob - 0.0) ** 2)

    return EvalMetrics(
        n_events=len(events),
        n_hit_forecasts=n_hit_forecasts,
        mae_h=bootstrap_ci(abs_errs, np.mean, seed=seed + 1),
        median_ae_h=bootstrap_ci(abs_errs, np.median, seed=seed + 2),
        crps_h=bootstrap_ci(crps_vals, np.mean, seed=seed + 3),
        cov_50=bootstrap_ci(cov_50_vals, np.mean, seed=seed + 4),
        cov_90=bootstrap_ci(cov_90_vals, np.mean, seed=seed + 5),
        mean_width_h=bootstrap_ci(widths, np.mean, seed=seed + 6),
        pit_counts=pit_histogram(pits, bins=10),
        brier_score=bootstrap_ci(brier_vals, np.mean, seed=seed + 7) if brier_vals else None,
    )


def evaluate_enlil_baseline(events: list[CalibrationEvent], seed: int = 0) -> EnlilMetrics:
    """Evaluate DONKI ENLIL point forecasts (degenerate CRPS = |obs - est|)."""
    abs_errs: list[float] = []
    excluded = 0
    for ev in events:
        if ev.enlil_arrival_time is None or ev.obs_arrival_time is None:
            excluded += 1
            continue
        abs_errs.append(abs((ev.obs_arrival_time - ev.enlil_arrival_time).total_seconds() / 3600.0))
    return EnlilMetrics(
        n_events=len(abs_errs),
        n_excluded_no_enlil=excluded,
        mae_h=bootstrap_ci(abs_errs, np.mean, seed=seed + 11),
        median_ae_h=bootstrap_ci(abs_errs, np.median, seed=seed + 12),
        crps_h=bootstrap_ci(abs_errs, np.mean, seed=seed + 13),
    )


def fit_priors_nelder_mead(
    train_events: list[CalibrationEvent],
    base_config: EnsembleConfig | None = None,
    n_members: int = 1000,
    seed: int = 0,
    maxiter: int = 120,
) -> tuple[EnsembleConfig, dict[str, Any]]:
    """Tune 6 DBM/direction hyperparameters to minimize mean arrival CRPS via Nelder-Mead."""
    base = base_config or EnsembleConfig()
    x0 = np.array(
        [
            math.log10(base.priors.gamma_low),
            math.log10(base.priors.gamma_high),
            base.priors.w_mean,
            base.priors.w_sigma,
            base.priors.v0_rel_sigma,
            base.sigma_lon_deg,
        ],
        dtype=float,
    )

    def _unpack(x: np.ndarray) -> EnsembleConfig | None:
        g_lo_exp, g_hi_exp, w_mean, w_sigma, v0_sig, lon_sig = [float(v) for v in x]
        if not (-8.7 <= g_lo_exp <= -7.0) or not (-7.7 <= g_hi_exp <= -6.0):
            return None
        g_lo = 10.0**g_lo_exp
        g_hi = 10.0**g_hi_exp
        if g_hi <= 1.2 * g_lo:
            return None
        if not (300.0 <= w_mean <= 550.0) or not (15.0 <= w_sigma <= 150.0):
            return None
        if not (0.03 <= v0_sig <= 0.30) or not (3.0 <= lon_sig <= 25.0):
            return None
        priors = Priors(
            v0_rel_sigma=v0_sig,
            gamma_low=g_lo,
            gamma_high=g_hi,
            w_mean=w_mean,
            w_sigma=w_sigma,
            w_min=base.priors.w_min,
            w_max=base.priors.w_max,
        )
        return EnsembleConfig(
            config_version="priors-v1",
            priors=priors,
            r0_km=base.r0_km,
            sigma_lon_deg=lon_sig,
            sigma_lat_deg=base.sigma_lat_deg,
            sigma_half_angle_deg=base.sigma_half_angle_deg,
            flank_margin_deg=base.flank_margin_deg,
            ephemeris_dir=base.ephemeris_dir,
            ephemeris_file=base.ephemeris_file,
        )

    def _objective(x: np.ndarray) -> float:
        cfg = _unpack(x)
        if cfg is None:
            return 1e6
        crps_list: list[float] = []
        for idx, ev in enumerate(train_events):
            assert ev.obs_arrival_time is not None and ev.analysis.time21_5 is not None
            obs_h = (ev.obs_arrival_time - ev.analysis.time21_5).total_seconds() / 3600.0
            samples_h, _ = _simulate_event_hours(ev, cfg, n_members=n_members, seed=seed + idx * 17)
            crps_list.append(crps_empirical(samples_h, obs_h))
        return float(np.mean(crps_list))

    res = minimize(_objective, x0, method="Nelder-Mead", options={"maxiter": maxiter, "xatol": 1e-2, "fatol": 1e-2})
    best_cfg = _unpack(res.x) or base
    info = {
        "method": "Nelder-Mead",
        "n_train_events": len(train_events),
        "n_members_opt": n_members,
        "seed": seed,
        "maxiter": maxiter,
        "nfev": int(res.nfev),
        "nit": int(res.nit),
        "train_crps_h": float(res.fun),
    }
    return best_cfg, info


def load_priors_config(path: Path) -> tuple[EnsembleConfig, float]:
    """Load frozen priors config JSON and return ``(EnsembleConfig, spread_inflation_k)``."""
    data = json.loads(path.read_text(encoding="utf-8"))
    p = data["priors"]
    priors = Priors(
        v0_rel_sigma=float(p["v0_rel_sigma"]),
        gamma_low=float(p["gamma_low"]),
        gamma_high=float(p["gamma_high"]),
        w_mean=float(p["w_mean"]),
        w_sigma=float(p["w_sigma"]),
        w_min=float(p.get("w_min", 250.0)),
        w_max=float(p.get("w_max", 700.0)),
    )
    cfg = EnsembleConfig(
        config_version=str(data.get("config_version", "priors-v1")),
        priors=priors,
        sigma_lon_deg=float(data.get("sigma_lon_deg", 10.0)),
        sigma_lat_deg=float(data.get("sigma_lat_deg", 5.0)),
        sigma_half_angle_deg=float(data.get("sigma_half_angle_deg", 5.0)),
        flank_margin_deg=float(data.get("flank_margin_deg", 10.0)),
    )
    return cfg, float(data.get("spread_inflation_k", 1.0))


def apply_spread_inflation(samples: np.ndarray, k: float) -> np.ndarray:
    """Scale member deviations from the ensemble median by scalar ``k``."""
    x = np.asarray(samples, dtype=float)
    if k == 1.0:
        return x
    med = float(np.median(x))
    return med + k * (x - med)


def brier_skill_score(probs: list[float], outcomes: list[float]) -> tuple[float, float, float]:
    """Return ``(brier, brier_climatology, brier_skill_score)``."""
    p = np.asarray(probs, dtype=float)
    y = np.asarray(outcomes, dtype=float)
    brier = float(np.mean((p - y) ** 2))
    p_clim = float(np.mean(y))
    brier_clim = p_clim * (1.0 - p_clim)
    bss = 1.0 - (brier / brier_clim) if brier_clim > 0.0 else float("nan")
    return brier, brier_clim, bss


def reliability_diagram(
    probs: list[float],
    outcomes: list[float],
    n_bins: int = 5,
) -> list[dict[str, float | int]]:
    """Compute binned reliability statistics over ``[0, 1]``."""
    p = np.asarray(probs, dtype=float)
    y = np.asarray(outcomes, dtype=float)
    edges = np.linspace(0.0, 1.0, n_bins + 1)
    bins: list[dict[str, float | int]] = []
    for b in range(n_bins):
        lo, hi = float(edges[b]), float(edges[b + 1])
        mask = (p >= lo) & (p <= hi if b == n_bins - 1 else p < hi)
        cnt = int(np.sum(mask))
        bins.append(
            {
                "bin": f"[{lo:.1f}, {hi:.1f}{']' if b == n_bins - 1 else ')'}",
                "count": cnt,
                "mean_pred": float(np.mean(p[mask])) if cnt > 0 else float("nan"),
                "emp_rate": float(np.mean(y[mask])) if cnt > 0 else float("nan"),
            }
        )
    return bins


def save_priors_config(
    cfg: EnsembleConfig,
    info: dict[str, Any],
    out_path: Path,
    spread_inflation_k: float = 1.0,
) -> Path:
    payload = {
        "config_version": cfg.config_version,
        "spread_inflation_k": spread_inflation_k,
        "priors": {
            "v0_rel_sigma": cfg.priors.v0_rel_sigma,
            "gamma_low": cfg.priors.gamma_low,
            "gamma_high": cfg.priors.gamma_high,
            "w_mean": cfg.priors.w_mean,
            "w_sigma": cfg.priors.w_sigma,
            "w_min": cfg.priors.w_min,
            "w_max": cfg.priors.w_max,
        },
        "sigma_lon_deg": cfg.sigma_lon_deg,
        "sigma_lat_deg": cfg.sigma_lat_deg,
        "sigma_half_angle_deg": cfg.sigma_half_angle_deg,
        "flank_margin_deg": cfg.flank_margin_deg,
        "fit_metadata": info,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(payload, indent=2, sort_keys=True) + "\n")
    return out_path
