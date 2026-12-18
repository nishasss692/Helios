"""Schedule scoring against truth mask and bootstrap aggregation over events. OWNER: Person A."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from core.benchmarks.calibration import bootstrap_ci
from core.contracts import Action, JobQueueConstraints, JobType, SchedulePlan


@dataclass(frozen=True)
class PlanScore:
    delivered_value: float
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

    delivered = 0.0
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
        if job.type == JobType.CRITICAL_COMMAND:
            crit_exposed += exposed_h
        if exposed_h == 0:
            delivered += job.value

    # Idle clean hours wasted while any missed/deferred job was eligible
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
        delivered_value=delivered,
        critical_commands_exposed_h=crit_exposed,
        idle_hours_wasted=idle_wasted,
        jobs_missed_deadline=missed,
    )


def aggregate_plan_scores(scores: list[PlanScore], seed: int = 0) -> dict[str, tuple[float, float, float]]:
    """Bootstrap 95% CIs over events for all four schedule metrics."""
    return {
        "delivered_value": bootstrap_ci([s.delivered_value for s in scores], seed=seed + 1),
        "critical_commands_exposed_h": bootstrap_ci([float(s.critical_commands_exposed_h) for s in scores], seed=seed + 2),
        "idle_hours_wasted": bootstrap_ci([float(s.idle_hours_wasted) for s in scores], seed=seed + 3),
        "jobs_missed_deadline": bootstrap_ci([float(s.jobs_missed_deadline) for s in scores], seed=seed + 4),
    }
