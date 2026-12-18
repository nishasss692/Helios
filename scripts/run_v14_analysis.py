"""Protocol v1.4 analysis on 2022 TRAIN and 2023 validation (reads data/snapshots/train only)."""
from __future__ import annotations

import tempfile
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import numpy as np

from core.benchmarks.calibration import apply_spread_inflation, load_priors_config
from core.benchmarks.jobs_generator import generate_synthetic_queue
from core.benchmarks.metrics import PlanScore, paired_bootstrap_comparison, score_plan
from core.benchmarks.planners import (
    replan_after_observation,
    run_helios_planner,
    run_naive_planner,
    run_oracle_planner,
)
from core.benchmarks.run_benchmark import (
    HORIZON_HOURS,
    _arrival_anchor_h,
    _earth_geometry,
    load_year_events_with_audit,
)
from core.benchmarks.truth import build_truth_mask
from core.physics.ensemble import EnsembleConfig, ObserverTrack, ObsMode, assimilate_shock, run_cme_ensemble
from core.risk_scheduler import EnsembleRiskInput, RiskConfig

DURATIONS = (12.0, 24.0, 36.0)
RISK_AVERSION = 0.25


def _run_year(year: int, snap_dir: Path, ens_cfg: EnsembleConfig, def_cfg: EnsembleConfig, k_infl: float, risk_cfg: RiskConfig) -> None:
    hits, clean_fa, _, sta_by_cme = load_year_events_with_audit(year, snap_dir, ens_cfg, final=False)
    events = hits + clean_fa

    # Precompute ensembles, queues, and geometries once per event
    base_events = []
    for idx, ev in enumerate(events):
        g = _earth_geometry(ev.forecast_time, ev.forecast_time + timedelta(hours=HORIZON_HOURS))
        anchor = _arrival_anchor_h(ev, ens_cfg)
        q = generate_synthetic_queue("earth-demo", ev.forecast_time, horizon_hours=HORIZON_HOURS, seed=idx, arrival_anchor_h=anchor)
        s_v11, arr_v11 = run_cme_ensemble(ev.analysis, "earth", ev.forecast_time, n=1000, seed=idx, config=ens_cfg)
        arr_infl = {**arr_v11, "arrival_hours": apply_spread_inflation(arr_v11["arrival_hours"], k_infl)}
        s_def, arr_def = run_cme_ensemble(ev.analysis, "earth", ev.forecast_time, n=1000, seed=idx, config=def_cfg)
        base_events.append((idx, ev, g, q, s_v11, arr_v11, arr_infl, s_def, arr_def))

    # 1. Robustness cross-matrix: planner duration x truth duration
    print(f"\n=== {year} ROBUSTNESS CROSS-MATRIX (hits + clean FA, n={len(events)}, ra={RISK_AVERSION}) ===")
    plans_by_pdur = {}
    for pdur in DURATIONS:
        cfg_p = replace(risk_cfg, disturbance_duration_h=pdur)
        p_hel_list = []
        p_nai_list = []
        for idx, ev, g, q, s_v11, _arr_v11, arr_infl, _s_def, _arr_def in base_events:
            p_n = run_naive_planner(q, g, cfg_p, seed=idx)
            p_h, _ = run_helios_planner(q, g, cfg_p, [EnsembleRiskInput(s_v11, arr_infl, ev.analysis)], seed=idx, risk_aversion=RISK_AVERSION)
            p_nai_list.append(p_n)
            p_hel_list.append(p_h)
        plans_by_pdur[pdur] = (p_nai_list, p_hel_list)

    for tdur in DURATIONS:
        truths = [
            build_truth_mask(g.timestamps, g, ev.obs_arrival_time, duration_h=tdur)
            for _idx, ev, g, *_ in base_events
        ]
        sc_o = [
            score_plan(run_oracle_planner(q, g, risk_cfg, truth, seed=idx), q, truth, g.timestamps)
            for (idx, _ev, g, q, *_), truth in zip(base_events, truths, strict=True)
        ]
        for pdur in DURATIONS:
            p_nai_list, p_hel_list = plans_by_pdur[pdur]
            sc_n = [score_plan(p_n, q, truth, g.timestamps) for (_, _, g, q, *_), p_n, truth in zip(base_events, p_nai_list, truths, strict=True)]
            sc_h = [score_plan(p_h, q, truth, g.timestamps) for (_, _, g, q, *_), p_h, truth in zip(base_events, p_hel_list, truths, strict=True)]
            pc = paired_bootstrap_comparison(sc_h, sc_n, sc_o, seed=0)
            dn, fg = pc.diff_vs_naive_utility, pc.frac_oracle_gap_utility
            print(f"  planner={pdur:2.0f}h x truth={tdur:2.0f}h | d_naive={dn[0]:+6.2f} [{dn[1]:+6.1f},{dn[2]:+6.1f}] | frac_gap={fg[0]:+6.2%} [{fg[1]:+6.2%},{fg[2]:+6.2%}]")

    # 2. Paired within-HELIOS ablations (24h/24h) & 3. Critical exposure analysis
    truths_24 = [build_truth_mask(g.timestamps, g, ev.obs_arrival_time, duration_h=24.0) for _idx, ev, g, *_ in base_events]
    p_nai_24, p_hel_24 = plans_by_pdur[24.0]
    sc_n24 = [score_plan(p_n, q, t, g.timestamps) for (_, _, g, q, *_), p_n, t in zip(base_events, p_nai_24, truths_24, strict=True)]
    sc_h24 = [score_plan(p_h, q, t, g.timestamps) for (_, _, g, q, *_), p_h, t in zip(base_events, p_hel_24, truths_24, strict=True)]
    sc_o24 = [score_plan(run_oracle_planner(q, g, risk_cfg, t, seed=idx), q, t, g.timestamps) for (idx, _, g, q, *_), t in zip(base_events, truths_24, strict=True)]

    ab_scores: dict[str, list[PlanScore]] = {
        "default_priors": [],
        "no_inflation": [],
        "assim_published": [],
        "assim_latency": [],
        "assim_idealized": [],
    }
    for (idx, ev, g, q, s_v11, arr_v11, _arr_infl, s_def, arr_def), p_hel, truth in zip(base_events, p_hel_24, truths_24, strict=True):
        p_def, _ = run_helios_planner(q, g, risk_cfg, [EnsembleRiskInput(s_def, arr_def, ev.analysis)], seed=idx, risk_aversion=RISK_AVERSION)
        ab_scores["default_priors"].append(score_plan(p_def, q, truth, g.timestamps))

        p_noinf, _ = run_helios_planner(q, g, risk_cfg, [EnsembleRiskInput(s_v11, arr_v11, ev.analysis)], seed=idx, risk_aversion=RISK_AVERSION)
        ab_scores["no_inflation"].append(score_plan(p_noinf, q, truth, g.timestamps))

        sta = sta_by_cme.get(ev.cme_id)
        for key, mode in [("assim_published", "published"), ("assim_latency", "latency"), ("assim_idealized", "idealized")]:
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
                            obs_mode=obs_mode, seed=idx, config=ens_cfg,
                        )
                        stem = s_post.ensemble_id.replace(":", "-")
                        loaded = dict(np.load(ens_cfg.out_dir / f"{stem}.npz"))
                        loaded["arrival_hours"] = apply_spread_inflation(loaded["arrival_hours"], k_infl)
                        p_m = replan_after_observation(
                            p_hel, q, obs_as_of, g, risk_cfg, [EnsembleRiskInput(s_post, loaded, ev.analysis)],
                            seed=idx, risk_aversion=RISK_AVERSION,
                        )
                    except ValueError:
                        pass
            ab_scores[key].append(score_plan(p_m, q, truth, g.timestamps))

    print(f"\n=== {year} PAIRED WITHIN-HELIOS ABLATIONS (ablation minus full HELIOS) ===")
    for name, scs in ab_scores.items():
        pc = paired_bootstrap_comparison(scs, sc_h24, sc_o24, seed=0)
        du = pc.diff_vs_naive_utility  # baseline here is sc_h24
        dc = pc.diff_vs_naive_crit_exp_h
        print(f"  {name:18s} - helios | d_util={du[0]:+6.2f} [{du[1]:+6.1f},{du[2]:+6.1f}] | d_crit={dc[0]:+.3f}h [{dc[1]:+.3f},{dc[2]:+.3f}]")

    print(f"\n=== {year} CRITICAL COMMANDS EXPOSURE (HELIOS vs Naive & Oracle) ===")
    pc_hn = paired_bootstrap_comparison(sc_h24, sc_n24, sc_o24, seed=0)
    dcn, dco = pc_hn.diff_vs_naive_crit_exp_h, pc_hn.diff_vs_oracle_crit_exp_h
    worse_cnt = sum(1 for sh, sn in zip(sc_h24, sc_n24, strict=True) if sh.critical_commands_exposed_h > sn.critical_commands_exposed_h)
    better_cnt = sum(1 for sh, sn in zip(sc_h24, sc_n24, strict=True) if sh.critical_commands_exposed_h < sn.critical_commands_exposed_h)
    print(f"  HELIOS - Naive : {dcn[0]:+.3f}h [{dcn[1]:+.3f},{dcn[2]:+.3f}]")
    print(f"  HELIOS - Oracle: {dco[0]:+.3f}h [{dco[1]:+.3f},{dco[2]:+.3f}]")
    print(f"  Events where HELIOS exposure > Naive: {worse_cnt}/{len(events)} (and < Naive: {better_cnt}/{len(events)})")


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
    def_cfg = EnsembleConfig(out_dir=tmp_dir, observer_tracks={"stereo a": track})
    risk_cfg = RiskConfig.from_json(Path("config/risk_weights_v0.json"))
    for yr in (2022, 2023):
        _run_year(yr, snap_dir, ens_cfg, def_cfg, k_infl, risk_cfg)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
