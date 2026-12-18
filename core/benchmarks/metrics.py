"""Schedule scoring against truth mask and bootstrap aggregation over events. OWNER: Person A."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

import numpy as np

from core.benchmarks.calibration import bootstrap_ci
from core.contracts import Action, JobQueueConstraints, JobType, SchedulePlan


@dataclass(frozen=True)
class PlanScore:
    on_time_utility: float
    delivered_value: float
    late_delivery: int
    critical_commands_exposed_h: int
    idle_hours_wasted: int
    jobs_missed_deadline: int


def score_plan(
    plan: SchedulePlan,
    queue: JobQueueConstraints,
    truth_mask: list[bool],
    hours: list[datetime],
) -> PlanScore:
    """Score a ``SchedulePlan`` against the ground-truth hourly degradation mask."""
    jobs_by_id = {j.id: j for j in queue.jobs}
    truth_by_h = dict(zip(hours, truth_mask, strict=True))
    used_hours: set[datetime] = set()

    on_time_util = 0.0
    delivered = 0.0
    late_cnt = 0
    crit_exposed = 0
    missed = len(plan.infeasible)

    for a in plan.assignments:
        job = jobs_by_id[a.job_id]
        if a.action == Action.DEFER or a.window_start is None or a.window_end is None:
            missed += 1
            continue
        win_hours = [h for h in hours if a.window_start <= h < a.window_end]
        used_hours.update(win_hours)
        exposed_h = sum(1 for h in win_hours if truth_by_h.get(h, False))
        is_late = a.window_end > job.deadline
        if is_late:
            late_cnt += 1
        if job.type == JobType.CRITICAL_COMMAND:
            crit_exposed += exposed_h
        if exposed_h == 0:
            delivered += job.value
            if not is_late:
                on_time_util += job.value

    missed_jobs = [jobs_by_id[i.job_id] for i in plan.infeasible] + [
        jobs_by_id[a.job_id] for a in plan.assignments if a.action == Action.DEFER
    ]
    idle_wasted = 0
    if missed_jobs:
        for h, deg in zip(hours, truth_mask, strict=True):
            if not deg and h not in used_hours:
                if any(j.earliest_start <= h < j.deadline for j in missed_jobs):
                    idle_wasted += 1

    return PlanScore(
        on_time_utility=on_time_util,
        delivered_value=delivered,
        late_delivery=late_cnt,
        critical_commands_exposed_h=crit_exposed,
        idle_hours_wasted=idle_wasted,
        jobs_missed_deadline=missed,
    )


def aggregate_plan_scores(scores: list[PlanScore], seed: int = 0) -> dict[str, tuple[float, float, float]]:
    """Bootstrap 95% CIs over events for all schedule metrics."""
    return {
        "on_time_utility": bootstrap_ci([s.on_time_utility for s in scores], seed=seed + 1),
        "delivered_value": bootstrap_ci([s.delivered_value for s in scores], seed=seed + 2),
        "late_delivery": bootstrap_ci([float(s.late_delivery) for s in scores], seed=seed + 3),
        "critical_commands_exposed_h": bootstrap_ci(
            [float(s.critical_commands_exposed_h) for s in scores], seed=seed + 4
        ),
        "idle_hours_wasted": bootstrap_ci([float(s.idle_hours_wasted) for s in scores], seed=seed + 5),
        "jobs_missed_deadline": bootstrap_ci([float(s.jobs_missed_deadline) for s in scores], seed=seed + 6),
    }


@dataclass(frozen=True)
class PairedComparison:
    diff_vs_naive_utility: tuple[float, float, float]
    diff_vs_naive_crit_exp_h: tuple[float, float, float]
    diff_vs_oracle_utility: tuple[float, float, float]
    diff_vs_oracle_crit_exp_h: tuple[float, float, float]
    frac_oracle_gap_utility: tuple[float, float, float]


def paired_bootstrap_comparison(
    scores: list[PlanScore],
    naive_scores: list[PlanScore],
    oracle_scores: list[PlanScore],
    seed: int = 0,
    n_boot: int = 1000,
) -> PairedComparison:
    """Compute paired per-event differences vs Naive and Oracle and fraction of Oracle gap captured."""
    n = len(scores)
    if n == 0 or len(naive_scores) != n or len(oracle_scores) != n:
        raise ValueError("scores, naive_scores, and oracle_scores must have equal non-zero length.")

    u = np.array([s.on_time_utility for s in scores], dtype=float)
    u_n = np.array([s.on_time_utility for s in naive_scores], dtype=float)
    u_o = np.array([s.on_time_utility for s in oracle_scores], dtype=float)
    c = np.array([float(s.critical_commands_exposed_h) for s in scores], dtype=float)
    c_n = np.array([float(s.critical_commands_exposed_h) for s in naive_scores], dtype=float)
    c_o = np.array([float(s.critical_commands_exposed_h) for s in oracle_scores], dtype=float)

    du_n = u - u_n
    dc_n = c - c_n
    du_o = u - u_o
    dc_o = c - c_o
    gap_u = u_o - u_n

    rng = np.random.default_rng(seed)
    idx = rng.integers(0, n, size=(n_boot, n))

    def _ci(arr: np.ndarray) -> tuple[float, float, float]:
        est = float(np.mean(arr))
        boots = np.mean(arr[idx], axis=1)
        lo, hi = np.quantile(boots, [0.025, 0.975])
        return est, float(lo), float(hi)

    num_pt = float(np.mean(du_n))
    den_pt = float(np.mean(gap_u))
    frac_pt = num_pt / den_pt if abs(den_pt) > 1e-9 else 0.0
    num_b = np.mean(du_n[idx], axis=1)
    den_b = np.mean(gap_u[idx], axis=1)
    frac_b = np.divide(num_b, den_b, out=np.zeros_like(num_b), where=np.abs(den_b) > 1e-9)
    f_lo, f_hi = np.quantile(frac_b, [0.025, 0.975])

    return PairedComparison(
        diff_vs_naive_utility=_ci(du_n),
        diff_vs_naive_crit_exp_h=_ci(dc_n),
        diff_vs_oracle_utility=_ci(du_o),
        diff_vs_oracle_crit_exp_h=_ci(dc_o),
        frac_oracle_gap_utility=(frac_pt, float(f_lo), float(f_hi)),
    )
