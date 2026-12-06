"""TRAIN-only (2022-2023) diagnostics: fair ENLIL comparison, spread inflation k, Brier audit. OWNER: Person A."""
from __future__ import annotations

from pathlib import Path

import numpy as np

from core.benchmarks.calibration import (
    TRAIN_AS_OF,
    CalibrationEvent,
    _is_usable_analysis,
    _simulate_event_hours,
    apply_spread_inflation,
    brier_skill_score,
    evaluate_enlil_baseline,
    evaluate_ensemble,
    fit_priors_nelder_mead,
    load_priors_config,
    load_train_calibration_events,
    reliability_diagram,
    save_priors_config,
)
from core.ingestion.loader import load_dataset
from core.ingestion.normalize import CMEAnalysis
from core.physics.ensemble import EnsembleConfig, dedupe_analyses, solve_target_arrival_geometry
from core.physics.matching import match_cmes_and_shocks


def _fmt_ci(t: tuple[float, float, float]) -> str:
    return f"{t[0]:.2f} [{t[1]:.2f}, {t[2]:.2f}]"


def _fair_enlil_events(snapshot_dir: Path, cfg: EnsembleConfig) -> list[CalibrationEvent]:
    ds = load_dataset(
        as_of=TRAIN_AS_OF,
        snapshot_dir=snapshot_dir,
        snapshot_filename="donki_snapshot.json",
        offline=True,
        allow_non_train=False,
    )
    deduped = dedupe_analyses(ds.cme_analyses or [], as_of=TRAIN_AS_OF)
    by_cme: dict[str, list[CMEAnalysis]] = {}
    for d in deduped:
        if d.analysis.associated_cme_id:
            by_cme.setdefault(d.analysis.associated_cme_id, []).append(d.analysis)

    rep = match_cmes_and_shocks(ds.cmes or [], ds.ips or [])
    matched_earth = {m.cme_id: m for m in rep.matches if m.location.lower() == "earth"}
    out: list[CalibrationEvent] = []

    for cid, m in sorted(matched_earth.items()):
        c_ans = [a for a in by_cme.get(cid, []) if _is_usable_analysis(a)]
        enlil_runs = [
            (e.model_completion_time, e.estimated_shock_arrival_time, a)
            for a in c_ans
            for e in a.enlil_list
            if e.model_completion_time is not None and e.estimated_shock_arrival_time is not None
        ]
        if not enlil_runs:
            continue
        enlil_runs.sort(key=lambda x: x[0])
        t_enlil, est_arr, owner_analysis = enlil_runs[0]
        # Latest usable analysis published by T_enlil (or owner_analysis if submission_time == T_enlil)
        avail = [a for a in c_ans if a.submission_time is not None and a.submission_time <= t_enlil]
        chosen = sorted(avail, key=lambda a: a.submission_time)[-1] if avail else owner_analysis  # type: ignore[arg-type]
        assert chosen.time21_5 is not None and chosen.speed is not None
        dist_km, lon_deg, lat_deg, _ = solve_target_arrival_geometry(
            "earth",
            chosen.time21_5,
            chosen.speed,
            cfg.priors,
            cfg.r0_km,
            cfg.ephemeris_dir,
            cfg.ephemeris_file,
        )
        out.append(
            CalibrationEvent(
                cme_id=cid,
                year=m.ips.event_time.year,
                forecast_time=t_enlil,
                analysis=chosen,
                obs_arrival_time=m.ips.event_time,
                enlil_arrival_time=est_arr,
                target_distance_km=dist_km,
                target_lon_deg=lon_deg,
                target_lat_deg=lat_deg,
            )
        )
    return out


def _fit_spread_k(events: list[CalibrationEvent], cfg: EnsembleConfig, seed: int = 0) -> float:
    cached: list[tuple[np.ndarray, float]] = []
    for idx, ev in enumerate(events):
        assert ev.obs_arrival_time is not None and ev.analysis.time21_5 is not None
        obs_h = (ev.obs_arrival_time - ev.analysis.time21_5).total_seconds() / 3600.0
        samples_h, _ = _simulate_event_hours(ev, cfg, n_members=5000, seed=seed + idx * 17)
        cached.append((samples_h, obs_h))

    for k in np.linspace(1.0, 4.0, 301):
        hits = 0
        for samples_h, obs_h in cached:
            sc = apply_spread_inflation(samples_h, float(k))
            p05, p95 = np.quantile(sc, [0.05, 0.95])
            if p05 <= obs_h <= p95:
                hits += 1
        if hits / len(cached) >= 0.90:
            return round(float(k), 2)
    return 4.0


def main() -> int:
    snap_dir = Path("data/snapshots/full")
    base_cfg = EnsembleConfig()
    v1_cfg, _ = load_priors_config(Path("config/dbm_priors_v1.json"))

    # 1. Fair ENLIL comparison at as_of = first ENLIL model_completion_time
    print("=== 1. FAIR ENLIL COMPARISON (as_of = first ENLIL model_completion_time) ===")
    fair_events = _fair_enlil_events(snap_dir, v1_cfg)
    for label, sub in [
        ("2022", [e for e in fair_events if e.year == 2022]),
        ("2023", [e for e in fair_events if e.year == 2023]),
        ("2022-2023", fair_events),
    ]:
        m_def = evaluate_ensemble(sub, base_cfg, n_members=5000, seed=0)
        m_v1 = evaluate_ensemble(sub, v1_cfg, n_members=5000, seed=0)
        m_enl = evaluate_enlil_baseline(sub, seed=0)
        print(f"\n[{label}] n={len(sub)}")
        print(f"  Default priors : MAE={_fmt_ci(m_def.mae_h)}h, CRPS={_fmt_ci(m_def.crps_h)}h, Cov50={_fmt_ci(m_def.cov_50)}, Cov90={_fmt_ci(m_def.cov_90)}")
        print(f"  Priors v1      : MAE={_fmt_ci(m_v1.mae_h)}h, CRPS={_fmt_ci(m_v1.crps_h)}h, Cov50={_fmt_ci(m_v1.cov_50)}, Cov90={_fmt_ci(m_v1.cov_90)}")
        print(f"  DONKI ENLIL    : MAE={_fmt_ci(m_enl.mae_h)}h, CRPS={_fmt_ci(m_enl.crps_h)}h")

    # 2. Spread inflation k fit on 2022, evaluated on 2023
    print("\n=== 2. SPREAD INFLATION k (fit on 2022 -> evaluate on 2023) ===")
    pos_events, neg_2023 = load_train_calibration_events(snap_dir, config=base_cfg)
    ev_2022 = [e for e in pos_events if e.year == 2022]
    ev_2023 = [e for e in pos_events if e.year == 2023]
    cal_2022_cfg, _ = fit_priors_nelder_mead(ev_2022, base_config=base_cfg, seed=0)
    k_opt = _fit_spread_k(ev_2022, cal_2022_cfg, seed=0)
    m_no_k = evaluate_ensemble(ev_2023, cal_2022_cfg, non_hit_events=neg_2023, n_members=5000, seed=0, spread_inflation_k=1.0)
    m_with_k = evaluate_ensemble(ev_2023, cal_2022_cfg, non_hit_events=neg_2023, n_members=5000, seed=0, spread_inflation_k=k_opt)
    print(f"Fitted k on 2022 (target 90% cov): k = {k_opt:.2f}")
    print(f"  2023 without k (k=1.00): Cov50={_fmt_ci(m_no_k.cov_50)}, Cov90={_fmt_ci(m_no_k.cov_90)}, Width={_fmt_ci(m_no_k.mean_width_h)}h, CRPS={_fmt_ci(m_no_k.crps_h)}h, PIT={m_no_k.pit_counts}")
    print(f"  2023 with    k (k={k_opt:.2f}): Cov50={_fmt_ci(m_with_k.cov_50)}, Cov90={_fmt_ci(m_with_k.cov_90)}, Width={_fmt_ci(m_with_k.mean_width_h)}h, CRPS={_fmt_ci(m_with_k.crps_h)}h, PIT={m_with_k.pit_counts}")

    use_k = (m_with_k.cov_90[0] > m_no_k.cov_90[0]) and (m_with_k.crps_h[0] <= m_no_k.crps_h[0] + 0.5)
    print(f"Decision: use_k={use_k} (CRPS change = {m_with_k.crps_h[0] - m_no_k.crps_h[0]:+.2f}h)")
    if use_k:
        k_full = _fit_spread_k(pos_events, v1_cfg, seed=0)
        v1_1_cfg = EnsembleConfig(
            config_version="priors-v1.1",
            priors=v1_cfg.priors,
            sigma_lon_deg=v1_cfg.sigma_lon_deg,
            sigma_lat_deg=v1_cfg.sigma_lat_deg,
            sigma_half_angle_deg=v1_cfg.sigma_half_angle_deg,
            flank_margin_deg=v1_cfg.flank_margin_deg,
        )
        out_p = save_priors_config(
            v1_1_cfg,
            {"note": "priors-v1 with 2022-2023 spread inflation k", "k_2022_only": k_opt, "k_2022_2023": k_full},
            Path("config/dbm_priors_v1_1.json"),
            spread_inflation_k=k_full,
        )
        print(f"Saved {out_p} with k={k_full:.2f}")

    # 3. Brier diagnostics & non-hit audit on 2023
    print("\n=== 3. BRIER DIAGNOSTICS & NON-HIT AUDIT (2023) ===")
    ds = load_dataset(as_of=TRAIN_AS_OF, snapshot_dir=snap_dir, snapshot_filename="donki_snapshot.json", offline=True, allow_non_train=False)
    all_earth_ips = [s for s in (ds.ips or []) if (s.location or "").strip().lower() == "earth"]
    all_any_ips = list(ds.ips or [])

    probs_all: list[float] = []
    outcomes_all: list[float] = []
    for idx, ev in enumerate(ev_2023):
        _, hp = _simulate_event_hours(ev, cal_2022_cfg, n_members=5000, seed=idx * 17)
        probs_all.append(hp)
        outcomes_all.append(1.0)

    neg_clean_probs: list[float] = []
    near_earth_ips = 0
    near_any_ips = 0
    for idx, ev in enumerate(neg_2023):
        _, hp = _simulate_event_hours(ev, cal_2022_cfg, n_members=5000, seed=(len(ev_2023) + idx) * 17)
        probs_all.append(hp)
        outcomes_all.append(0.0)
        assert ev.enlil_arrival_time is not None
        has_earth = any(abs((s.event_time - ev.enlil_arrival_time).total_seconds()) <= 3 * 86400 for s in all_earth_ips)
        has_any = any(abs((s.event_time - ev.enlil_arrival_time).total_seconds()) <= 3 * 86400 for s in all_any_ips)
        if has_earth:
            near_earth_ips += 1
        if has_any:
            near_any_ips += 1
        if not has_earth:
            neg_clean_probs.append(hp)

    brier, brier_clim, bss = brier_skill_score(probs_all, outcomes_all)
    print(f"All (43 hits + 27 non-hits): Brier={brier:.4f}, Brier_clim={brier_clim:.4f}, BSS={bss:+.4f}")
    print(f"Non-hit audit (of {len(neg_2023)} non-hits): within +-3d of ENLIL arrival: Earth_IPS={near_earth_ips}, Any_IPS={near_any_ips}")

    probs_excl = probs_all[: len(ev_2023)] + neg_clean_probs
    outcomes_excl = [1.0] * len(ev_2023) + [0.0] * len(neg_clean_probs)
    brier_e, brier_clim_e, bss_e = brier_skill_score(probs_excl, outcomes_excl)
    print(f"Excluding {near_earth_ips} Earth-IPS-nearby non-hits ({len(ev_2023)} hits + {len(neg_clean_probs)} clean non-hits): Brier={brier_e:.4f}, Brier_clim={brier_clim_e:.4f}, BSS={bss_e:+.4f}")

    print("Reliability (5 bins, all 70 events):")
    for row in reliability_diagram(probs_all, outcomes_all, n_bins=5):
        print(f"  {row['bin']}: count={row['count']:2d}, mean_pred={row['mean_pred']:.3f}, emp_rate={row['emp_rate']:.3f}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
