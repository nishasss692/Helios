"""Protocol-locked benchmark runner (2023 dry run; 2024 requires explicit --final). OWNER: Person A."""
from __future__ import annotations

import argparse
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

from core.benchmarks.calibration import (
    CalibrationEvent,
    _is_usable_analysis,
    _latest_enlil_at_tf,
    apply_spread_inflation,
    load_priors_config,
)
from core.benchmarks.jobs_generator import generate_synthetic_queue
from core.benchmarks.metrics import (
    PairedComparison,
    PlanScore,
    aggregate_plan_scores,
    paired_bootstrap_comparison,
    score_plan,
)
from core.benchmarks.planners import (
    replan_after_observation,
    run_helios_planner,
    run_naive_planner,
    run_oracle_planner,
    run_rule_based_planner,
)
from core.benchmarks.truth import build_truth_mask
from core.ingestion.loader import load_dataset
from core.ingestion.normalize import IPS, CMEAnalysis
from core.physics.dbm import arrival_time_s
from core.physics.ensemble import (
    EnsembleConfig,
    ObserverTrack,
    ObsMode,
    assimilate_shock,
    dedupe_analyses,
    run_cme_ensemble,
    solve_target_arrival_geometry,
)
from core.physics.geometry import GeometryConfig, compute_geometry_series
from core.physics.matching import match_cmes_and_shocks
from core.risk_scheduler import EnsembleRiskInput, RiskConfig

HORIZON_HOURS = 120
FALSE_ALARM_WINDOW_DAYS = 3.0


@dataclass(frozen=True)
class UncertainFalseAlarm:
    cme_id: str
    enlil_arrival_time: datetime
    nearby_earth_ips_ids: tuple[str, ...]


@dataclass(frozen=True)
class LabelAudit:
    year: int
    n_hits: int
    n_clean_false_alarms: int
    n_uncertain: int
    uncertain: tuple[UncertainFalseAlarm, ...]


def load_year_events_with_audit(
    year: int,
    snapshot_dir: Path,
    cfg: EnsembleConfig,
    final: bool = False,
) -> tuple[list[CalibrationEvent], list[CalibrationEvent], LabelAudit, dict[str, IPS]]:
    """Load 1-to-1 Earth hits, clean false alarms (no Earth IPS within +-3d), and uncertain non-hits."""
    if year >= 2024 and not final:
        raise PermissionError(
            f"Refusing to read test/holdout year {year} without --final (2024 may only be run once)."
        )
    as_of = datetime(year, 12, 31, 23, 59, 59, tzinfo=timezone.utc)
    ds = load_dataset(
        as_of=as_of,
        snapshot_dir=snapshot_dir,
        snapshot_filename="donki_snapshot.json",
        offline=True,
        allow_non_train=(year >= 2024),
    )
    deduped = dedupe_analyses(ds.cme_analyses or [], as_of=as_of)
    by_cme: dict[str, list[CMEAnalysis]] = {}
    for d in deduped:
        if d.analysis.associated_cme_id:
            by_cme.setdefault(d.analysis.associated_cme_id, []).append(d.analysis)

    rep = match_cmes_and_shocks(ds.cmes or [], ds.ips or [])
    matched_earth = {
        m.cme_id: m for m in rep.matches if m.location.lower() == "earth" and m.ips.event_time.year == year
    }
    all_earth_ips = [s for s in (ds.ips or []) if (s.location or "").strip().lower() == "earth"]
    any_earth_ips_cmes = {cid for s in all_earth_ips for cid in s.linked_events}
    sta_by_cme = {m.cme_id: m.ips for m in rep.matches if m.location.lower() == "stereo a"}

    hits: list[CalibrationEvent] = []
    for cid, m in sorted(matched_earth.items()):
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
            "earth", first.time21_5, first.speed, cfg.priors, cfg.r0_km, cfg.ephemeris_dir, cfg.ephemeris_file
        )
        hits.append(
            CalibrationEvent(
                cme_id=cid,
                year=year,
                forecast_time=t_f,
                analysis=first,
                obs_arrival_time=m.ips.event_time,
                enlil_arrival_time=enlil_arr,
                target_distance_km=dist_km,
                target_lon_deg=lon_deg,
                target_lat_deg=lat_deg,
            )
        )

    clean_fa: list[CalibrationEvent] = []
    uncertain_list: list[UncertainFalseAlarm] = []
    window_s = FALSE_ALARM_WINDOW_DAYS * 86400.0
    for cme in sorted(ds.cmes or [], key=lambda c: c.activity_id):
        cid = cme.activity_id
        if cme.start_time.year != year or cid in any_earth_ips_cmes:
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
        nearby = tuple(
            s.activity_id
            for s in all_earth_ips
            if abs((s.event_time - enlil_arr).total_seconds()) <= window_s
        )
        if nearby:
            uncertain_list.append(
                UncertainFalseAlarm(
                    cme_id=cid,
                    enlil_arrival_time=enlil_arr,
                    nearby_earth_ips_ids=nearby,
                )
            )
            continue
        dist_km, lon_deg, lat_deg, _ = solve_target_arrival_geometry(
            "earth", first.time21_5, first.speed, cfg.priors, cfg.r0_km, cfg.ephemeris_dir, cfg.ephemeris_file
        )
        clean_fa.append(
            CalibrationEvent(
                cme_id=cid,
                year=year,
                forecast_time=t_f,
                analysis=first,
                obs_arrival_time=None,
                enlil_arrival_time=enlil_arr,
                target_distance_km=dist_km,
                target_lon_deg=lon_deg,
                target_lat_deg=lat_deg,
            )
        )

    audit = LabelAudit(
        year=year,
        n_hits=len(hits),
        n_clean_false_alarms=len(clean_fa),
        n_uncertain=len(uncertain_list),
        uncertain=tuple(uncertain_list),
    )
    return hits, clean_fa, audit, sta_by_cme


def _load_year_events(
    year: int,
    snapshot_dir: Path,
    cfg: EnsembleConfig,
    final: bool = False,
    include_false_alarms: bool = True,
) -> tuple[list[CalibrationEvent], dict[str, IPS]]:
    hits, clean_fa, _, sta_by_cme = load_year_events_with_audit(year, snapshot_dir, cfg, final=final)
    events = hits + clean_fa if include_false_alarms else hits
    return events, sta_by_cme


def _earth_geometry(start: datetime, end: datetime):
    g_raw = compute_geometry_series("mars-demo", start, end, GeometryConfig(step_minutes=60))
    n = len(g_raw.timestamps)
    return g_raw.model_copy(
        update={
            "mission_id": "earth-demo",
            "sep_angle_deg": [180.0] * n,
            "light_time_s": [5.0] * n,
            "occluded": [False] * n,
            "station_visible": {"dss-a": [True] * n},
            "conjunction_windows": [],
        }
    )


def _arrival_anchor_h(ev: CalibrationEvent, cfg: EnsembleConfig) -> float:
    if ev.enlil_arrival_time is not None:
        return (ev.enlil_arrival_time - ev.forecast_time).total_seconds() / 3600.0
    assert ev.analysis.speed is not None and ev.analysis.time21_5 is not None
    t_s = float(
        arrival_time_s(
            ev.analysis.speed, cfg.priors.w_mean, cfg.priors.gamma_low, ev.target_distance_km, r0=cfg.r0_km
        )
    )
    est_dt = ev.analysis.time21_5 + timedelta(seconds=t_s)
    return (est_dt - ev.forecast_time).total_seconds() / 3600.0


def select_rule_margin_2022(
    snapshot_dir: Path,
    risk_cfg: RiskConfig,
    ens_cfg: EnsembleConfig,
    margins: tuple[float, ...] = (0.0, 3.0, 6.0, 12.0, 24.0),
    seed: int = 0,
) -> tuple[float, list[tuple[float, float, float, float]]]:
    """Choose Rule-based margin m on 2022 TRAIN split only; return (best_m, grid_table)."""
    ev_2022, _ = _load_year_events(2022, snapshot_dir, ens_cfg, final=False)
    best_m = margins[0]
    best_score = float("-inf")
    grid_rows: list[tuple[float, float, float, float]] = []
    for m in margins:
        scores: list[PlanScore] = []
        for idx, ev in enumerate(ev_2022):
            g = _earth_geometry(ev.forecast_time, ev.forecast_time + timedelta(hours=HORIZON_HOURS))
            anchor = _arrival_anchor_h(ev, ens_cfg)
            q = generate_synthetic_queue("earth-demo", ev.forecast_time, horizon_hours=HORIZON_HOURS, seed=seed + idx, arrival_anchor_h=anchor)
            truth = build_truth_mask(g.timestamps, g, ev.obs_arrival_time, duration_h=risk_cfg.disturbance_duration_h)
            plan = run_rule_based_planner(
                q, g, risk_cfg, ev.enlil_arrival_time, margin_h=m, duration_h=risk_cfg.disturbance_duration_h, seed=seed + idx
            )
            scores.append(score_plan(plan, q, truth, g.timestamps))
        agg = aggregate_plan_scores(scores, seed=seed)
        obj = agg["on_time_utility"][0] - 50.0 * agg["critical_commands_exposed_h"][0]
        grid_rows.append((m, obj, agg["on_time_utility"][0], agg["critical_commands_exposed_h"][0]))
        if obj > best_score:
            best_score = obj
            best_m = m
    return best_m, grid_rows


def run_benchmark_detailed(
    year: int = 2023,
    snapshot_dir: Path = Path("data/snapshots/full"),
    final: bool = False,
    rule_margin_h: float = 6.0,
    seed: int = 0,
    n_members: int = 1000,
    include_false_alarms: bool = True,
    risk_aversion: float = 1.0,
    lateness_weight: float = 0.0,
) -> tuple[dict[str, dict[str, tuple[float, float, float]]], dict[str, PairedComparison]]:
    """Run Oracle, Naive, Rule-based, HELIOS, and ablations; return per-event summaries and paired CIs."""
    v11_cfg, k_infl = load_priors_config(Path("config/dbm_priors_v1_1.json"))
    track = ObserverTrack.from_horizons_json(Path("tests/physics/fixtures/stereoa_2022_2024.json"), name="STEREO A")
    tmp_dir = Path(tempfile.mkdtemp())
    ens_cfg = EnsembleConfig(
        config_version=v11_cfg.config_version,
        priors=v11_cfg.priors,
        sigma_lon_deg=v11_cfg.sigma_lon_deg,
        out_dir=tmp_dir,
        observer_tracks={"stereo a": track},
    )
    def_cfg = EnsembleConfig(out_dir=tmp_dir, observer_tracks={"stereo a": track})
    risk_cfg = RiskConfig.from_json(Path("config/risk_weights_v0.json"))
    no_floor_risk_cfg = RiskConfig(
        **{**risk_cfg.__dict__, "p_hit_floor": 0.0, "config_version": "risk-v0-nofloor"}
    )

    events, sta_by_cme = _load_year_events(
        year, snapshot_dir, ens_cfg, final=final, include_false_alarms=include_false_alarms
    )

    results: dict[str, list[PlanScore]] = {
        "oracle": [],
        "naive": [],
        "rule_based": [],
        "helios": [],
        "ablation_default_priors": [],
        "ablation_no_inflation": [],
        "ablation_no_hit_floor": [],
        "ablation_assim_published": [],
        "ablation_assim_latency": [],
        "ablation_assim_idealized": [],
    }

    for idx, ev in enumerate(events):
        g = _earth_geometry(ev.forecast_time, ev.forecast_time + timedelta(hours=HORIZON_HOURS))
        anchor = _arrival_anchor_h(ev, ens_cfg)
        q = generate_synthetic_queue("earth-demo", ev.forecast_time, horizon_hours=HORIZON_HOURS, seed=seed + idx, arrival_anchor_h=anchor)
        truth = build_truth_mask(g.timestamps, g, ev.obs_arrival_time, duration_h=risk_cfg.disturbance_duration_h)

        results["oracle"].append(
            score_plan(
                run_oracle_planner(q, g, risk_cfg, truth, seed=seed + idx, lateness_weight=lateness_weight),
                q, truth, g.timestamps,
            )
        )
        results["naive"].append(
            score_plan(
                run_naive_planner(q, g, risk_cfg, seed=seed + idx, lateness_weight=lateness_weight),
                q, truth, g.timestamps,
            )
        )
        results["rule_based"].append(
            score_plan(
                run_rule_based_planner(
                    q, g, risk_cfg, ev.enlil_arrival_time, margin_h=rule_margin_h,
                    duration_h=risk_cfg.disturbance_duration_h, seed=seed + idx, lateness_weight=lateness_weight,
                ),
                q, truth, g.timestamps,
            )
        )

        # HELIOS (priors-v1.1 + inflation + hit_floor)
        s_v11, arr_v11 = run_cme_ensemble(ev.analysis, "earth", ev.forecast_time, n=n_members, seed=seed + idx, config=ens_cfg)
        arr_infl = {**arr_v11, "arrival_hours": apply_spread_inflation(arr_v11["arrival_hours"], k_infl)}
        p_hel, _ = run_helios_planner(
            q, g, risk_cfg, [EnsembleRiskInput(s_v11, arr_infl, ev.analysis)],
            seed=seed + idx, risk_aversion=risk_aversion, lateness_weight=lateness_weight,
        )
        results["helios"].append(score_plan(p_hel, q, truth, g.timestamps))

        # Ablation: no spread inflation
        p_noinf, _ = run_helios_planner(
            q, g, risk_cfg, [EnsembleRiskInput(s_v11, arr_v11, ev.analysis)],
            seed=seed + idx, risk_aversion=risk_aversion, lateness_weight=lateness_weight,
        )
        results["ablation_no_inflation"].append(score_plan(p_noinf, q, truth, g.timestamps))

        # Ablation: no hit floor
        p_nofl, _ = run_helios_planner(
            q, g, no_floor_risk_cfg, [EnsembleRiskInput(s_v11, arr_infl, ev.analysis)],
            seed=seed + idx, risk_aversion=risk_aversion, lateness_weight=lateness_weight,
        )
        results["ablation_no_hit_floor"].append(score_plan(p_nofl, q, truth, g.timestamps))

        # Ablation: default priors
        s_def, arr_def = run_cme_ensemble(ev.analysis, "earth", ev.forecast_time, n=n_members, seed=seed + idx, config=def_cfg)
        p_def, _ = run_helios_planner(
            q, g, risk_cfg, [EnsembleRiskInput(s_def, arr_def, ev.analysis)],
            seed=seed + idx, risk_aversion=risk_aversion, lateness_weight=lateness_weight,
        )
        results["ablation_default_priors"].append(score_plan(p_def, q, truth, g.timestamps))

        # Assimilation modes: freeze jobs already started before obs_as_of and replan remaining
        sta = sta_by_cme.get(ev.cme_id)
        for mode_key, mode in [
            ("ablation_assim_published", "published"),
            ("ablation_assim_latency", "latency"),
            ("ablation_assim_idealized", "idealized"),
        ]:
            obs_mode: ObsMode = mode  # type: ignore[assignment]
            p_m = p_hel
            if sta is not None:
                gate = (
                    sta.submission_time
                    if mode == "published"
                    else (sta.event_time + timedelta(hours=ens_cfg.obs_latency_h) if mode == "latency" else sta.event_time)
                )
                before_earth = ev.obs_arrival_time is None or (gate is not None and gate < ev.obs_arrival_time)
                if gate is not None and before_earth and gate <= ev.forecast_time + timedelta(hours=HORIZON_HOURS):
                    try:
                        obs_as_of = max(gate, ev.forecast_time)
                        s_post, _ = assimilate_shock(
                            s_v11, arr_v11, ev.analysis, sta, as_of=obs_as_of,
                            obs_mode=obs_mode, seed=seed + idx, config=ens_cfg,
                        )
                        stem = s_post.ensemble_id.replace(":", "-")
                        loaded = dict(np.load(ens_cfg.out_dir / f"{stem}.npz"))
                        loaded["arrival_hours"] = apply_spread_inflation(loaded["arrival_hours"], k_infl)
                        p_m = replan_after_observation(
                            p_hel, q, obs_as_of, g, risk_cfg, [EnsembleRiskInput(s_post, loaded, ev.analysis)],
                            seed=seed + idx, risk_aversion=risk_aversion, lateness_weight=lateness_weight,
                        )
                    except ValueError:
                        pass
            results[mode_key].append(score_plan(p_m, q, truth, g.timestamps))

    summary = {name: aggregate_plan_scores(sc, seed=seed) for name, sc in results.items()}
    paired = {
        name: paired_bootstrap_comparison(sc, results["naive"], results["oracle"], seed=seed)
        for name, sc in results.items()
    }
    return summary, paired


def run_benchmark(
    year: int = 2023,
    snapshot_dir: Path = Path("data/snapshots/full"),
    final: bool = False,
    rule_margin_h: float = 6.0,
    seed: int = 0,
    n_members: int = 1000,
    include_false_alarms: bool = True,
    risk_aversion: float = 1.0,
    lateness_weight: float = 0.0,
) -> dict[str, dict[str, tuple[float, float, float]]]:
    """Run Oracle, Naive, Rule-based, HELIOS, and ablations for ``year`` (per-event means + 95% CIs)."""
    summary, _ = run_benchmark_detailed(
        year=year,
        snapshot_dir=snapshot_dir,
        final=final,
        rule_margin_h=rule_margin_h,
        seed=seed,
        n_members=n_members,
        include_false_alarms=include_false_alarms,
        risk_aversion=risk_aversion,
        lateness_weight=lateness_weight,
    )
    return summary


@dataclass(frozen=True)
class FrontierPoint:
    planner: str
    param_name: str
    param_value: float
    metrics: dict[str, tuple[float, float, float]]


def compute_frontier(
    year: int = 2022,
    snapshot_dir: Path = Path("data/snapshots/full"),
    final: bool = False,
    include_false_alarms: bool = True,
    margin_grid: tuple[float, ...] = (0.0, 3.0, 6.0, 12.0, 24.0),
    risk_aversion_grid: tuple[float, ...] = (0.0, 0.05, 0.1, 0.25, 0.5, 1.0, 2.0),
    seed: int = 0,
    n_members: int = 1000,
    lateness_weight: float = 0.0,
) -> list[FrontierPoint]:
    """Compute critical exposure vs on_time_utility frontier for Naive, Rule-based, and HELIOS."""
    v11_cfg, k_infl = load_priors_config(Path("config/dbm_priors_v1_1.json"))
    tmp_dir = Path(tempfile.mkdtemp())
    ens_cfg = EnsembleConfig(
        config_version=v11_cfg.config_version,
        priors=v11_cfg.priors,
        sigma_lon_deg=v11_cfg.sigma_lon_deg,
        out_dir=tmp_dir,
    )
    risk_cfg = RiskConfig.from_json(Path("config/risk_weights_v0.json"))
    events, _ = _load_year_events(year, snapshot_dir, ens_cfg, final=final, include_false_alarms=include_false_alarms)

    cached: list[tuple[CalibrationEvent, object, object, list[bool], EnsembleRiskInput]] = []
    for idx, ev in enumerate(events):
        g = _earth_geometry(ev.forecast_time, ev.forecast_time + timedelta(hours=HORIZON_HOURS))
        anchor = _arrival_anchor_h(ev, ens_cfg)
        q = generate_synthetic_queue("earth-demo", ev.forecast_time, horizon_hours=HORIZON_HOURS, seed=seed + idx, arrival_anchor_h=anchor)
        truth = build_truth_mask(g.timestamps, g, ev.obs_arrival_time, duration_h=risk_cfg.disturbance_duration_h)
        s_v11, arr_v11 = run_cme_ensemble(ev.analysis, "earth", ev.forecast_time, n=n_members, seed=seed + idx, config=ens_cfg)
        arr_infl = {**arr_v11, "arrival_hours": apply_spread_inflation(arr_v11["arrival_hours"], k_infl)}
        cached.append((ev, g, q, truth, EnsembleRiskInput(s_v11, arr_infl, ev.analysis)))

    out: list[FrontierPoint] = []
    # Oracle & Naive
    for name, fn in [
        ("oracle", lambda idx, ev, g, q, truth: run_oracle_planner(q, g, risk_cfg, truth, seed=seed + idx, lateness_weight=lateness_weight)),
        ("naive", lambda idx, ev, g, q, truth: run_naive_planner(q, g, risk_cfg, seed=seed + idx, lateness_weight=lateness_weight)),
    ]:
        sc = [score_plan(fn(idx, ev, g, q, truth), q, truth, g.timestamps) for idx, (ev, g, q, truth, _) in enumerate(cached)]  # type: ignore[arg-type]
        out.append(FrontierPoint(planner=name, param_name="none", param_value=0.0, metrics=aggregate_plan_scores(sc, seed=seed)))

    # Rule-based margin grid
    for m in margin_grid:
        sc = [
            score_plan(
                run_rule_based_planner(
                    q, g, risk_cfg, ev.enlil_arrival_time, margin_h=m,  # type: ignore[arg-type]
                    duration_h=risk_cfg.disturbance_duration_h, seed=seed + idx, lateness_weight=lateness_weight,
                ),
                q, truth, g.timestamps,  # type: ignore[arg-type]
            )
            for idx, (ev, g, q, truth, _) in enumerate(cached)
        ]
        out.append(FrontierPoint(planner="rule_based", param_name="margin_h", param_value=m, metrics=aggregate_plan_scores(sc, seed=seed)))

    # HELIOS risk_aversion grid
    for ra in risk_aversion_grid:
        sc = []
        for idx, (_ev, g, q, truth, eri) in enumerate(cached):
            p_hel, _ = run_helios_planner(
                q, g, risk_cfg, [eri], seed=seed + idx, risk_aversion=ra, lateness_weight=lateness_weight  # type: ignore[arg-type]
            )
            sc.append(score_plan(p_hel, q, truth, g.timestamps))  # type: ignore[arg-type]
        out.append(FrontierPoint(planner="helios", param_name="risk_aversion", param_value=ra, metrics=aggregate_plan_scores(sc, seed=seed)))

    return out


def print_label_audit(audit: LabelAudit) -> None:
    print(f"--- Label Audit ({audit.year}) ---")
    print(
        f"  hits (1-to-1 Earth IPS)={audit.n_hits}, "
        f"clean_false_alarms (ENLIL Earth, no Earth IPS within +-{FALSE_ALARM_WINDOW_DAYS:.0f}d)={audit.n_clean_false_alarms}, "
        f"uncertain (excluded)={audit.n_uncertain}"
    )
    for u in audit.uncertain:
        print(f"    uncertain: {u.cme_id} | enlil_arr={u.enlil_arrival_time.isoformat()} | nearby_ips={list(u.nearby_earth_ips_ids)}")


def _print_summary(
    title: str,
    summary: dict[str, dict[str, tuple[float, float, float]]],
    paired: dict[str, PairedComparison] | None = None,
) -> None:
    print(f"\n=== {title} (per-event means [95% bootstrap CI]) ===")
    for planner, metrics in summary.items():
        ut = metrics["on_time_utility"]
        dv = metrics["delivered_value"]
        ce = metrics["critical_commands_exposed_h"]
        ld = metrics["late_delivery"]
        iw = metrics["idle_hours_wasted"]
        md = metrics["jobs_missed_deadline"]
        print(
            f"{planner:26s} | on_time={ut[0]:6.1f} [{ut[1]:.1f},{ut[2]:.1f}] | "
            f"val={dv[0]:6.1f} | crit_exp={ce[0]:.2f}h [{ce[1]:.2f},{ce[2]:.2f}] | "
            f"late={ld[0]:.2f} | idle={iw[0]:.1f}h | missed={md[0]:.2f}"
        )
    if "oracle" in summary and "naive" in summary:
        gap_u = summary["oracle"]["on_time_utility"][0] - summary["naive"]["on_time_utility"][0]
        gap_c = summary["oracle"]["critical_commands_exposed_h"][0] - summary["naive"]["critical_commands_exposed_h"][0]
        print(f"  Stake gap (oracle - naive): on_time_utility={gap_u:+.2f}, critical_commands_exposed_h={gap_c:+.2f}h")
    if paired is not None:
        print(f"\n--- Paired Comparisons ({title}) ---")
        for planner, pc in paired.items():
            dn = pc.diff_vs_naive_utility
            do = pc.diff_vs_oracle_utility
            dcn = pc.diff_vs_naive_crit_exp_h
            dco = pc.diff_vs_oracle_crit_exp_h
            fg = pc.frac_oracle_gap_utility
            print(
                f"{planner:26s} | d_naive={dn[0]:+6.2f} [{dn[1]:+.1f},{dn[2]:+.1f}] | "
                f"d_oracle={do[0]:+6.2f} [{do[1]:+.1f},{do[2]:+.1f}] | "
                f"frac_gap={fg[0]:+5.2%} [{fg[1]:+.2%},{fg[2]:+.2%}] | "
                f"dc_naive={dcn[0]:+.3f}h | dc_oracle={dco[0]:+.3f}h"
            )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run HELIOS benchmark (2023 dry run; 2024 requires explicit --final).")
    parser.add_argument("--year", type=int, default=2023)
    parser.add_argument("--snapshot-dir", default="data/snapshots/full")
    parser.add_argument("--final", action="store_true", help="Required to run on 2024 test split (run once only)")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--risk-aversion", type=float, default=1.0)
    parser.add_argument("--rule-margin-h", type=float, default=None)
    args = parser.parse_args(argv)

    v11_cfg, _ = load_priors_config(Path("config/dbm_priors_v1_1.json"))
    risk_cfg = RiskConfig.from_json(Path("config/risk_weights_v0.json"))
    snap_dir = Path(args.snapshot_dir)

    print("False-alarm definition:")
    print("  v1.1: CMEs with ENLIL Earth estimate at T_f and not linked to any Earth IPS.")
    print(f"  v1.2 clean false alarms: ENLIL Earth estimate at T_f and NO Earth IPS (linked or not, ambiguous or not) within +-{FALSE_ALARM_WINDOW_DAYS:.0f}d of predicted arrival; rest marked uncertain and excluded.")
    for yr in sorted({2022, args.year}):
        _, _, audit, _ = load_year_events_with_audit(yr, snap_dir, v11_cfg, final=(yr >= 2024 and args.final))
        print_label_audit(audit)

    margin_h = args.rule_margin_h
    if margin_h is None:
        margin_h, grid = select_rule_margin_2022(snap_dir, risk_cfg, v11_cfg, seed=args.seed)
        print("\n2022 TRAIN Rule-based margin grid:")
        for m, obj, util, ce in grid:
            print(f"  m={m:4.1f}h -> obj={obj:6.2f} (on_time_utility={util:.1f}, crit_exp={ce:.2f}h)")
        print(f"Selected m = {margin_h:.1f} h")

    label = "FINAL 2024" if args.year == 2024 else f"DRY-RUN {args.year}"
    for subset_label, inc_fa in [("HITS ONLY", False), ("HITS + CLEAN FALSE ALARMS", True)]:
        summary, paired = run_benchmark_detailed(
            year=args.year, snapshot_dir=snap_dir, final=args.final,
            rule_margin_h=margin_h, seed=args.seed, include_false_alarms=inc_fa,
            risk_aversion=args.risk_aversion,
        )
        _print_summary(f"{label} [{subset_label}] (risk_aversion={args.risk_aversion})", summary, paired=paired)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
