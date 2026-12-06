"""Day-1 offline risk + schedule demo for Mars (Nov 15 CME) and Earth (Nov 22 CME). OWNER: Person A."""
from __future__ import annotations

import json
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from core.benchmarks.calibration import load_priors_config
from core.contracts import Job, JobQueueConstraints, JobType
from core.ingestion.normalize import NormalizedDataset
from core.physics.ensemble import EnsembleConfig, dedupe_analyses, run_cme_ensemble
from core.physics.geometry import GeometryConfig, compute_geometry_series
from core.risk_scheduler import EnsembleRiskInput, RiskConfig, compute_hourly_risk, schedule_jobs


def _write_json(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(text.rstrip() + "\n")


def main() -> int:
    ds = NormalizedDataset.model_validate_json(
        Path("data/snapshots/day1/day1_fixture.json").read_text(encoding="utf-8")
    )
    priors_cfg, k_infl = load_priors_config(Path("config/dbm_priors_v1_1.json"))
    risk_cfg = RiskConfig.from_json(Path("config/risk_weights_v0.json"))
    out_dir = Path("data/snapshots/day1/derived")
    ens_tmp = Path(tempfile.mkdtemp())
    ens_cfg = EnsembleConfig(
        config_version=priors_cfg.config_version,
        priors=priors_cfg.priors,
        sigma_lon_deg=priors_cfg.sigma_lon_deg,
        sigma_lat_deg=priors_cfg.sigma_lat_deg,
        sigma_half_angle_deg=priors_cfg.sigma_half_angle_deg,
        flank_margin_deg=priors_cfg.flank_margin_deg,
        out_dir=ens_tmp,
    )

    t_end_all = datetime(2023, 12, 10, 0, 0, tzinfo=timezone.utc)
    by_cme = {d.analysis.associated_cme_id: d.analysis for d in dedupe_analyses(ds.cme_analyses or [], t_end_all)}

    # --- 1. Mars around Nov 15 CME (during Nov 11-25 solar conjunction) ---
    t_mars_asof = datetime(2023, 11, 15, 18, 0, tzinfo=timezone.utc)
    t_mars_end = datetime(2023, 11, 27, 0, 0, tzinfo=timezone.utc)
    g_mars = compute_geometry_series("mars-demo", t_mars_asof, t_mars_end, GeometryConfig(step_minutes=60))
    a_mars = by_cme["2023-11-15T06:36:00-CME-001"]
    s_mars, arr_mars = run_cme_ensemble(a_mars, "mars", as_of=t_mars_asof, n=5000, seed=0, config=ens_cfg)
    risk_mars, diag_mars = compute_hourly_risk(
        g_mars, t_mars_asof, ensembles=[EnsembleRiskInput(s_mars, arr_mars, a_mars)], config=risk_cfg
    )
    jobs_mars = JobQueueConstraints(
        mission_id="mars-demo",
        as_of=t_mars_asof,
        jobs=[
            Job(
                id="SYNTH-MARS-CMD-1",
                type=JobType.CRITICAL_COMMAND,
                size_mb=25.0,
                value=100.0,
                earliest_start=t_mars_asof,
                deadline=datetime(2023, 11, 26, 18, 0, tzinfo=timezone.utc),
                max_loss_prob=0.50,
            ),
            Job(
                id="SYNTH-MARS-SCI-1",
                type=JobType.SCIENCE_DOWNLINK,
                size_mb=100.0,
                value=60.0,
                earliest_start=t_mars_asof,
                deadline=datetime(2023, 11, 26, 23, 0, tzinfo=timezone.utc),
                max_loss_prob=0.80,
            ),
            Job(
                id="SYNTH-MARS-CMD-IMPOSSIBLE",
                type=JobType.CRITICAL_COMMAND,
                size_mb=25.0,
                value=90.0,
                earliest_start=t_mars_asof,
                deadline=datetime(2023, 11, 20, 0, 0, tzinfo=timezone.utc),
                max_loss_prob=0.50,
            ),
        ],
    )
    plan_mars = schedule_jobs(jobs_mars, risk_mars, g_mars, seed=0, bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h)

    # --- 2. Earth around Nov 22 CME ---
    t_earth_asof = datetime(2023, 11, 23, 19, 0, tzinfo=timezone.utc)
    t_earth_end = datetime(2023, 11, 27, 12, 0, tzinfo=timezone.utc)
    g_earth_raw = compute_geometry_series("mars-demo", t_earth_asof, t_earth_end, GeometryConfig(step_minutes=60))
    n_ge = len(g_earth_raw.timestamps)
    g_earth = g_earth_raw.model_copy(
        update={
            "mission_id": "earth-demo",
            "sep_angle_deg": [180.0] * n_ge,
            "light_time_s": [5.0] * n_ge,  # L1 ~ 1.5M km (~5s light time)
            "occluded": [False] * n_ge,
            "station_visible": {"dss-goldstone": [True] * n_ge, "dss-madrid": [True] * n_ge, "dss-canberra": [True] * n_ge},
            "conjunction_windows": [],
        }
    )
    a_earth = by_cme["2023-11-22T21:36:00-CME-001"]
    s_earth, arr_earth = run_cme_ensemble(a_earth, "earth", as_of=t_earth_asof, n=5000, seed=0, config=ens_cfg)
    risk_earth, diag_earth = compute_hourly_risk(
        g_earth, t_earth_asof, ensembles=[EnsembleRiskInput(s_earth, arr_earth, a_earth)], config=risk_cfg
    )
    jobs_earth = JobQueueConstraints(
        mission_id="earth-demo",
        as_of=t_earth_asof,
        jobs=[
            Job(
                id="SYNTH-EARTH-CMD-1",
                type=JobType.CRITICAL_COMMAND,
                size_mb=50.0,
                value=100.0,
                earliest_start=t_earth_asof,
                deadline=t_earth_asof + timedelta(hours=6),
                max_loss_prob=0.30,
            ),
            Job(
                id="SYNTH-EARTH-SCI-1",
                type=JobType.SCIENCE_DOWNLINK,
                size_mb=100.0,
                value=70.0,
                earliest_start=datetime(2023, 11, 25, 6, 0, tzinfo=timezone.utc),
                deadline=datetime(2023, 11, 27, 6, 0, tzinfo=timezone.utc),
                max_loss_prob=0.35,
            ),
        ],
    )
    plan_earth = schedule_jobs(jobs_earth, risk_earth, g_earth, seed=0, bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h)

    _write_json(out_dir / "risk_mars.json", risk_mars.model_dump_json(indent=2))
    _write_json(out_dir / "plan_mars.json", plan_mars.model_dump_json(indent=2))
    _write_json(out_dir / "risk_earth.json", risk_earth.model_dump_json(indent=2))
    _write_json(out_dir / "plan_earth.json", plan_earth.model_dump_json(indent=2))
    _write_json(
        out_dir / "meta.json",
        json.dumps(
            {
                "_synthetic_jobs": True,
                "priors_version": priors_cfg.config_version,
                "spread_inflation_k": k_infl,
                "risk_config_version": risk_cfg.config_version,
                "hit_floor_diagnostics": [d.__dict__ for d in (diag_mars + diag_earth)],
            },
            indent=2,
            sort_keys=True,
        ),
    )

    print("=== MARS DAY-1 RISK (Nov 15 CME + Conjunction) ===")
    print("Hit floor diag:", diag_mars)
    for h, r, pg, plos, ploc, pgnd in zip(
        risk_mars.hours, risk_mars.r_total, risk_mars.p_geom, risk_mars.p_los_cme, risk_mars.p_local, risk_mars.p_ground, strict=True
    ):
        if h.hour in (0, 12) or r >= 0.85:
            if h.hour in (0, 12):
                print(f"  {h.isoformat()} R={r:.3f} (geom={pg:.2f}, los={plos:.2f}, loc={ploc:.2f}, gnd={pgnd:.2f})")
    print("Mars Plan:")
    for a in plan_mars.assignments:
        print(f"  {a.job_id}: {a.action.value} [{a.window_start}..{a.window_end}] loss={a.loss_prob:.3f} | {a.rationale}")
    for inf in plan_mars.infeasible:
        print(f"  INFEASIBLE {inf.job_id}: {inf.reason}")

    print("\n=== EARTH DAY-1 RISK (Nov 22 CME) ===")
    print("Hit floor diag:", diag_earth)
    for h, r, ploc, pgnd in zip(risk_earth.hours, risk_earth.r_total, risk_earth.p_local, risk_earth.p_ground, strict=True):
        if r > 0.05 or h.hour in (0, 12):
            print(f"  {h.isoformat()} R={r:.3f} (loc={ploc:.2f}, gnd={pgnd:.2f})")
    print("Earth Plan:")
    for a in plan_earth.assignments:
        print(f"  {a.job_id}: {a.action.value} [{a.window_start}..{a.window_end}] loss={a.loss_prob:.3f} | {a.rationale}")
    for inf in plan_earth.infeasible:
        print(f"  INFEASIBLE {inf.job_id}: {inf.reason}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
