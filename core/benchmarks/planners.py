"""Baseline (Naive, Rule-based) and HELIOS planners for benchmarking. OWNER: Person A."""
from __future__ import annotations

from datetime import datetime, timedelta

from core.contracts import GeometrySeries, JobQueueConstraints, RiskSeries, SchedulePlan
from core.risk_scheduler import EnsembleRiskInput, RiskConfig, compute_hourly_risk, schedule_jobs


def run_naive_planner(
    queue: JobQueueConstraints,
    geometry: GeometrySeries,
    risk_cfg: RiskConfig,
    seed: int = 0,
    lateness_weight: float = 0.05,
) -> SchedulePlan:
    """Geometry-only baseline: ignores all CME ensembles."""
    risk, _ = compute_hourly_risk(geometry, queue.as_of, ensembles=(), config=risk_cfg)
    return schedule_jobs(
        queue,
        risk,
        geometry,
        seed=seed,
        bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
        lateness_weight=lateness_weight,
    )


def run_oracle_planner(
    queue: JobQueueConstraints,
    geometry: GeometrySeries,
    risk_cfg: RiskConfig,
    truth_mask: list[bool],
    seed: int = 0,
    lateness_weight: float = 0.05,
) -> SchedulePlan:
    """Oracle planner: sees exact ground-truth hourly degradation mask."""
    base_risk, _ = compute_hourly_risk(geometry, queue.as_of, ensembles=(), config=risk_cfg)
    r_tot = [1.0 if deg else 0.0 for deg in truth_mask]
    oracle_risk = RiskSeries(
        mission_id=base_risk.mission_id,
        as_of=base_risk.as_of,
        config_version="oracle",
        hours=base_risk.hours,
        r_total=r_tot,
        p_geom=base_risk.p_geom,
        p_los_cme=base_risk.p_los_cme,
        p_local=r_tot,
        p_ground=base_risk.p_ground,
    )
    return schedule_jobs(
        queue,
        oracle_risk,
        geometry,
        seed=seed,
        bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
        lateness_weight=lateness_weight,
    )


def run_rule_based_planner(
    queue: JobQueueConstraints,
    geometry: GeometrySeries,
    risk_cfg: RiskConfig,
    enlil_est: datetime | None,
    margin_h: float = 6.0,
    duration_h: float = 24.0,
    seed: int = 0,
    lateness_weight: float = 0.05,
) -> SchedulePlan:
    """Rule-based baseline: blocks [ENLIL_est - margin_h, ENLIL_est + margin_h + duration_h].

    When ``enlil_est`` is ``None``, explicitly falls back to Naive (geometry-only) with
    ``config_version='rule_fallback_to_naive'``.
    """
    base_risk, _ = compute_hourly_risk(geometry, queue.as_of, ensembles=(), config=risk_cfg)
    if enlil_est is None:
        plan = schedule_jobs(
            queue,
            base_risk,
            geometry,
            seed=seed,
            bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
            lateness_weight=lateness_weight,
        )
        return plan.model_copy(update={"config_version": "rule_fallback_to_naive"})

    win_start = enlil_est - timedelta(hours=margin_h)
    win_end = enlil_est + timedelta(hours=margin_h + duration_h)
    r_tot = [
        1.0 if win_start <= h < win_end else r
        for h, r in zip(base_risk.hours, base_risk.r_total, strict=True)
    ]
    rule_risk = RiskSeries(
        mission_id=base_risk.mission_id,
        as_of=base_risk.as_of,
        config_version=f"rule-m{int(margin_h)}h",
        hours=base_risk.hours,
        r_total=r_tot,
        p_geom=base_risk.p_geom,
        p_los_cme=base_risk.p_los_cme,
        p_local=[1.0 if win_start <= h < win_end else 0.0 for h in base_risk.hours],
        p_ground=base_risk.p_ground,
    )
    return schedule_jobs(
        queue,
        rule_risk,
        geometry,
        seed=seed,
        bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
        lateness_weight=lateness_weight,
    )


def run_helios_planner(
    queue: JobQueueConstraints,
    geometry: GeometrySeries,
    risk_cfg: RiskConfig,
    ensembles: list[EnsembleRiskInput],
    seed: int = 0,
    risk_aversion: float = 1.0,
    lateness_weight: float = 0.05,
) -> tuple[SchedulePlan, RiskSeries]:
    """Full HELIOS risk-aware planner."""
    risk, _ = compute_hourly_risk(geometry, queue.as_of, ensembles=ensembles, config=risk_cfg)
    plan = schedule_jobs(
        queue,
        risk,
        geometry,
        seed=seed,
        bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
        risk_aversion=risk_aversion,
        lateness_weight=lateness_weight,
    )
    return plan, risk


def replan_after_observation(
    prior_plan: SchedulePlan,
    queue: JobQueueConstraints,
    obs_as_of: datetime,
    geometry: GeometrySeries,
    risk_cfg: RiskConfig,
    ensembles: list[EnsembleRiskInput],
    seed: int = 0,
    risk_aversion: float = 1.0,
    lateness_weight: float = 0.05,
) -> SchedulePlan:
    """Freeze jobs already started before ``obs_as_of`` and replan only remaining jobs."""
    frozen = [
        a
        for a in prior_plan.assignments
        if a.window_start is not None and a.window_start < obs_as_of
    ]
    frozen_ids = {a.job_id for a in frozen}
    remaining_jobs = [j for j in queue.jobs if j.id not in frozen_ids]
    if not remaining_jobs:
        return prior_plan.model_copy(update={"as_of": obs_as_of})

    rem_queue = queue.model_copy(update={"as_of": obs_as_of, "jobs": remaining_jobs})
    post_risk, _ = compute_hourly_risk(geometry, obs_as_of, ensembles=ensembles, config=risk_cfg)
    replanned = schedule_jobs(
        rem_queue,
        post_risk,
        geometry,
        seed=seed,
        bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
        risk_aversion=risk_aversion,
        lateness_weight=lateness_weight,
    )
    return replanned.model_copy(update={"assignments": frozen + replanned.assignments})
