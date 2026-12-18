"""2022 TRAIN-only v1.3 diagnostics: CMD audit, k_i & duration sweep, paired reporting, exploratory strata."""
from __future__ import annotations

import tempfile
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import numpy as np

from core.benchmarks.calibration import apply_spread_inflation, load_priors_config
from core.benchmarks.jobs_generator import generate_synthetic_queue
from core.benchmarks.metrics import PlanScore, aggregate_plan_scores, paired_bootstrap_comparison, score_plan
from core.benchmarks.planners import (
    replan_after_observation,
    run_helios_planner,
    run_naive_planner,
    run_oracle_planner,
    run_rule_based_planner,
)
from core.benchmarks.run_benchmark import (
    HORIZON_HOURS,
    _arrival_anchor_h,
    _earth_geometry,
    load_year_events_with_audit,
)
from core.benchmarks.truth import build_truth_mask
from core.contracts import JobType
from core.physics.ensemble import EnsembleConfig, ObserverTrack, assimilate_shock, run_cme_ensemble
from core.risk_scheduler import EnsembleRiskInput, RiskConfig


def main() -> int:
    snap_dir = Path("data/snapshots/train")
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
    risk_cfg = RiskConfig.from_json(Path("config/risk_weights_v0.json"))
    hits, clean_fa, _, sta_by_cme = load_year_events_with_audit(2022, snap_dir, ens_cfg, final=False)
    events = hits + clean_fa

    cached = []
    for idx, ev in enumerate(events):
        g = _earth_geometry(ev.forecast_time, ev.forecast_time + timedelta(hours=HORIZON_HOURS))
        anchor = _arrival_anchor_h(ev, ens_cfg)
        q = generate_synthetic_queue("earth-demo", ev.forecast_time, horizon_hours=HORIZON_HOURS, seed=idx, arrival_anchor_h=anchor)
        truth = build_truth_mask(g.timestamps, g, ev.obs_arrival_time, duration_h=24.0)
        s_v11, arr_v11 = run_cme_ensemble(ev.analysis, "earth", ev.forecast_time, n=1000, seed=idx, config=ens_cfg)
        arr_infl = {**arr_v11, "arrival_hours": apply_spread_inflation(arr_v11["arrival_hours"], k_infl)}
        p_n = run_naive_planner(q, g, risk_cfg, seed=idx)
        p_o = run_oracle_planner(q, g, risk_cfg, truth, seed=idx)
        p_r = run_rule_based_planner(q, g, risk_cfg, ev.enlil_arrival_time, margin_h=3.0, duration_h=24.0, seed=idx)
        p_h, _ = run_helios_planner(q, g, risk_cfg, [EnsembleRiskInput(s_v11, arr_infl, ev.analysis)], seed=idx, risk_aversion=0.25)
        cached.append((idx, ev, g, q, truth, s_v11, arr_v11, arr_infl, p_n, p_o, p_r, p_h))

    # 1. CMD audit on first 10 2022 events
    print("=== 2022 CRITICAL COMMAND AUDIT (first 10 events, risk_aversion=0.25) ===")
    hr_total = 0
    for idx, ev, g, q, truth, _s_v11, _arr_v11, _arr_infl, p_n, p_o, _p_r, p_h in cached:
        truth_by_h = dict(zip(g.timestamps, truth, strict=True))
        for a in p_h.assignments:
            if "high_risk_fallback" in a.constraints_applied:
                hr_total += 1
        if idx < 10:
            cmd_j = next(j for j in q.jobs if j.type == JobType.CRITICAL_COMMAND)
            an = next(a for a in p_n.assignments if a.job_id == cmd_j.id)
            ah = next(a for a in p_h.assignments if a.job_id == cmd_j.id)
            ao = next(a for a in p_o.assignments if a.job_id == cmd_j.id)
            ov_n = sum(1 for h in g.timestamps if an.window_start and an.window_end and an.window_start <= h < an.window_end and truth_by_h[h])
            ov_h = sum(1 for h in g.timestamps if ah.window_start and ah.window_end and ah.window_start <= h < ah.window_end and truth_by_h[h])
            ov_o = sum(1 for h in g.timestamps if ao.window_start and ao.window_end and ao.window_start <= h < ao.window_end and truth_by_h[h])
            fmt = "%m-%d %H:%M"
            print(f"{ev.cme_id} | CMD [{cmd_j.earliest_start.strftime(fmt)}..{cmd_j.deadline.strftime(fmt)}]")
            print(f"  naive : [{an.window_start.strftime(fmt)}..{an.window_end.strftime(fmt)}] lp={an.loss_prob:.3f} ov={ov_n}h")
            print(f"  helios: [{ah.window_start.strftime(fmt)}..{ah.window_end.strftime(fmt)}] lp={ah.loss_prob:.3f} ov={ov_h}h ca={ah.constraints_applied}")
            print(f"  oracle: [{ao.window_start.strftime(fmt)}..{ao.window_end.strftime(fmt)}] lp={ao.loss_prob:.3f} ov={ov_o}h")
    print(f"Total high_risk_fallback uses across all {len(cached)} events: {hr_total}")

    # 2. Decision-risk alignment sweep: k_i in {v0, all 1.0} x disturbance_duration_h in {12, 24, 36}
    print("\n=== 2022 DECISION-RISK ALIGNMENT SWEEP (truth stays 24h, risk_aversion=0.25) ===")
    k_all1 = replace(risk_cfg, k_geom=1.0, k_los_cme=1.0, k_local=1.0, k_ground=1.0, config_version="risk-all1")
    sc_n = [score_plan(p_n, q, truth, g.timestamps) for _, _, g, q, truth, _, _, _, p_n, _, _, _ in cached]
    sc_o = [score_plan(p_o, q, truth, g.timestamps) for _, _, g, q, truth, _, _, _, _, p_o, _, _ in cached]
    sc_r = [score_plan(p_r, q, truth, g.timestamps) for _, _, g, q, truth, _, _, _, _, _, p_r, _ in cached]
    sc_h = [score_plan(p_h, q, truth, g.timestamps) for _, _, g, q, truth, _, _, _, _, _, _, p_h in cached]

    for k_label, k_cfg in [("v0", risk_cfg), ("all_1.0", k_all1)]:
        for dur in (12.0, 24.0, 36.0):
            cfg_d = replace(k_cfg, disturbance_duration_h=dur)
            scs: list[PlanScore] = []
            for idx, ev, g, q, truth, s_v11, _arr_v11, arr_infl, *_ in cached:
                p_sw, _ = run_helios_planner(q, g, cfg_d, [EnsembleRiskInput(s_v11, arr_infl, ev.analysis)], seed=idx, risk_aversion=0.25)
                scs.append(score_plan(p_sw, q, truth, g.timestamps))
            agg = aggregate_plan_scores(scs, seed=0)
            pc = paired_bootstrap_comparison(scs, sc_n, sc_o, seed=0)
            ut, ce, dn, fg = agg["on_time_utility"], agg["critical_commands_exposed_h"], pc.diff_vs_naive_utility, pc.frac_oracle_gap_utility
            print(
                f"k={k_label:7s} dur={dur:4.0f}h | on_time={ut[0]:6.2f} [{ut[1]:.1f},{ut[2]:.1f}] | "
                f"crit_exp={ce[0]:.2f}h [{ce[1]:.2f},{ce[2]:.2f}] | "
                f"d_naive={dn[0]:+6.2f} [{dn[1]:+.1f},{dn[2]:+.1f}] | frac_gap={fg[0]:+5.2%}"
            )

    # 3. Paired summary on 2022
    print("\n=== 2022 PAIRED REPORTING (hits + clean false alarms, n=35, per-event means) ===")
    for name, scs in [("oracle", sc_o), ("naive", sc_n), ("rule_based_3h", sc_r), ("helios_ra0.25", sc_h)]:
        pc = paired_bootstrap_comparison(scs, sc_n, sc_o, seed=0)
        dn, do, fg = pc.diff_vs_naive_utility, pc.diff_vs_oracle_utility, pc.frac_oracle_gap_utility
        print(
            f"{name:15s} | d_naive={dn[0]:+6.2f} [{dn[1]:+.1f},{dn[2]:+.1f}] | "
            f"d_oracle={do[0]:+6.2f} [{do[1]:+.1f},{do[2]:+.1f}] | frac_gap={fg[0]:+5.2%} [{fg[1]:+.2%},{fg[2]:+.2%}]"
        )

    # 4. EXPLORATORY stratification on 2022
    print("\n=== EXPLORATORY: 2022 STRATIFICATION (HELIOS - Naive paired differences) ===")
    has_sta: list[int] = []
    no_sta: list[int] = []
    widths: list[float] = []
    sc_lat: list[PlanScore] = []
    for i, (idx, ev, g, q, truth, s_v11, arr_v11, arr_infl, _p_n, _p_o, _p_r, p_h) in enumerate(cached):
        q05, q95 = np.quantile(arr_infl["arrival_hours"], [0.05, 0.95])
        widths.append(float(q95 - q05))
        sta = sta_by_cme.get(ev.cme_id)
        usable_sta = False
        p_m = p_h
        if sta is not None:
            gate = sta.event_time + timedelta(hours=ens_cfg.obs_latency_h)
            before_earth = ev.obs_arrival_time is None or gate < ev.obs_arrival_time
            if before_earth and gate <= ev.forecast_time + timedelta(hours=HORIZON_HOURS):
                try:
                    obs_as_of = max(gate, ev.forecast_time)
                    s_post, _ = assimilate_shock(s_v11, arr_v11, ev.analysis, sta, as_of=obs_as_of, obs_mode="latency", seed=idx, config=ens_cfg)
                    stem = s_post.ensemble_id.replace(":", "-")
                    loaded = dict(np.load(ens_cfg.out_dir / f"{stem}.npz"))
                    loaded["arrival_hours"] = apply_spread_inflation(loaded["arrival_hours"], k_infl)
                    p_m = replan_after_observation(p_h, q, obs_as_of, g, risk_cfg, [EnsembleRiskInput(s_post, loaded, ev.analysis)], seed=idx, risk_aversion=0.25)
                    usable_sta = True
                except ValueError:
                    pass
        sc_lat.append(score_plan(p_m, q, truth, g.timestamps))
        (has_sta if usable_sta else no_sta).append(i)

    for label, idxs, sc_use in [
        ("STEREO-A latency obs = YES (base HELIOS)", has_sta, sc_h),
        ("STEREO-A latency obs = YES (assim latency)", has_sta, sc_lat),
        ("STEREO-A latency obs = NO", no_sta, sc_h),
    ]:
        if idxs:
            pc = paired_bootstrap_comparison([sc_use[i] for i in idxs], [sc_n[i] for i in idxs], [sc_o[i] for i in idxs], seed=0)
            dn, dcn = pc.diff_vs_naive_utility, pc.diff_vs_naive_crit_exp_h
            print(f"  {label:44s} (n={len(idxs):2d}): d_util={dn[0]:+6.2f} [{dn[1]:+.1f},{dn[2]:+.1f}], d_crit={dcn[0]:+.3f}h")

    t1, t2 = np.quantile(widths, [1.0 / 3.0, 2.0 / 3.0])
    strata = [
        (f"Width T1 (<={t1:.1f}h)", [i for i, w in enumerate(widths) if w <= t1]),
        (f"Width T2 ({t1:.1f}..{t2:.1f}h)", [i for i, w in enumerate(widths) if t1 < w <= t2]),
        (f"Width T3 (>{t2:.1f}h)", [i for i, w in enumerate(widths) if w > t2]),
    ]
    for label, idxs in strata:
        pc = paired_bootstrap_comparison([sc_h[i] for i in idxs], [sc_n[i] for i in idxs], [sc_o[i] for i in idxs], seed=0)
        dn, dcn = pc.diff_vs_naive_utility, pc.diff_vs_naive_crit_exp_h
        print(f"  {label:44s} (n={len(idxs):2d}): d_util={dn[0]:+6.2f} [{dn[1]:+.1f},{dn[2]:+.1f}], d_crit={dcn[0]:+.3f}h")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
