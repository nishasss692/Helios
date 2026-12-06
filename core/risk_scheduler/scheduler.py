"""Deterministic greedy value-density scheduler over RiskSeries + GeometrySeries. OWNER: Person A."""
from __future__ import annotations

import math
from datetime import datetime, timedelta, timezone

from core.contracts import (
    Action,
    Assignment,
    GeometrySeries,
    Infeasible,
    JobQueueConstraints,
    JobType,
    Moratorium,
    RiskSeries,
    SchedulePlan,
)


def _require_utc(dt: datetime) -> datetime:
    if dt.tzinfo is None:
        raise ValueError("datetime must be timezone-aware (UTC). Naive datetimes are rejected.")
    return dt.astimezone(timezone.utc)


def _loss_prob(r_values: list[float]) -> float:
    surv = 1.0
    for r in r_values:
        surv *= 1.0 - min(max(r, 0.0), 1.0)
    return float(min(max(1.0 - surv, 0.0), 1.0))


def _all_moratoria(queue: JobQueueConstraints, geometry: GeometrySeries) -> list[tuple[str, Moratorium]]:
    out: list[tuple[str, Moratorium]] = [
        (f"moratorium:{idx}:{m.reason}", m) for idx, m in enumerate(queue.moratoria)
    ]
    for idx, cw in enumerate(geometry.conjunction_windows):
        if cw.moratorium_start is not None and cw.moratorium_end is not None:
            out.append(
                (
                    f"conjunction_moratorium:{idx}",
                    Moratorium(
                        start=cw.moratorium_start,
                        end=cw.moratorium_end,
                        reason=f"Solar conjunction moratorium (min_sep={cw.min_sep_deg:.2f} deg)",
                        blocks=[JobType.CRITICAL_COMMAND],
                    ),
                )
            )
    return out


def _hourly_station_visibility(
    hours: list[datetime],
    geometry: GeometrySeries,
) -> list[set[str]]:
    if not geometry.timestamps:
        return [set() for _ in hours]
    t0 = geometry.timestamps[0]
    step_s = (
        (geometry.timestamps[1] - geometry.timestamps[0]).total_seconds()
        if len(geometry.timestamps) > 1
        else 600.0
    )
    vis_per_hour: list[set[str]] = []
    for h in hours:
        idx = int(round((h - t0).total_seconds() / max(step_s, 1.0)))
        idx = min(max(idx, 0), len(geometry.timestamps) - 1)
        vis = {
            st
            for st, flags in geometry.station_visible.items()
            if flags[idx]
        }
        vis_per_hour.append(vis)
    return vis_per_hour


def schedule_jobs(
    queue: JobQueueConstraints,
    risk: RiskSeries,
    geometry: GeometrySeries,
    seed: int = 0,
    bandwidth_mb_per_h: float = 50.0,
    relay_available: bool = False,
    plan_id: str | None = None,
) -> SchedulePlan:
    """Greedily schedule jobs by value density with full constraint & rationale logging."""
    as_of = _require_utc(queue.as_of)
    hours = risk.hours
    n_h = len(hours)
    moratoria = _all_moratoria(queue, geometry)
    vis_stations = _hourly_station_visibility(hours, geometry)

    # Track remaining capacity per hour (if station_capacities provided, allocate per window;
    # otherwise allow bandwidth_mb_per_h per visible hour).
    cap_windows = [
        {"id": f"cap:{i}:{sc.station}", "sc": sc, "rem": sc.capacity_mb}
        for i, sc in enumerate(queue.station_capacities)
    ]
    hour_used_mb = [0.0] * n_h

    def _hour_available_mb(h_idx: int) -> float:
        h = hours[h_idx]
        vis = vis_stations[h_idx]
        if not vis:
            return 0.0
        if not cap_windows:
            return max(0.0, bandwidth_mb_per_h - hour_used_mb[h_idx])
        avail = 0.0
        for cw in cap_windows:
            sc = cw["sc"]
            if sc.station in vis and sc.start <= h < sc.end:
                avail += float(cw["rem"])
        return min(avail, max(0.0, bandwidth_mb_per_h - hour_used_mb[h_idx]))

    def _consume_hour_mb(h_idx: int, mb: float) -> None:
        hour_used_mb[h_idx] += mb
        if not cap_windows:
            return
        h = hours[h_idx]
        vis = vis_stations[h_idx]
        need = mb
        for cw in cap_windows:
            sc = cw["sc"]
            if sc.station in vis and sc.start <= h < sc.end and cw["rem"] > 0:
                take = min(float(cw["rem"]), need)
                cw["rem"] = float(cw["rem"]) - take
                need -= take
                if need <= 1e-9:
                    break

    ordered_jobs = sorted(
        queue.jobs,
        key=lambda j: (-j.value / max(j.size_mb, 1e-6), j.deadline, j.id),
    )

    assignments: list[Assignment] = []
    infeasible: list[Infeasible] = []

    for job in ordered_jobs:
        n_hours = max(1, math.ceil(job.size_mb / max(bandwidth_mb_per_h, 1e-6))) if job.size_mb > 0 else 1
        mb_per_slot = job.size_mb / n_hours if n_hours > 0 else 0.0
        win_start_bound = max(_require_utc(job.earliest_start), as_of)
        win_end_bound = _require_utc(job.deadline)

        # Collect candidate hour indices in [earliest_start, deadline)
        in_window = [i for i, h in enumerate(hours) if win_start_bound <= h < win_end_bound]
        if not in_window:
            if hours and win_end_bound > hours[-1]:
                assignments.append(
                    Assignment(
                        job_id=job.id,
                        action=Action.DEFER,
                        window_start=None,
                        window_end=None,
                        expected_value=job.value * (1.0 - job.max_loss_prob),
                        loss_prob=job.max_loss_prob,
                        risk_value=0.0,
                        constraints_applied=["horizon_defer"],
                        rationale="Job window extends beyond current risk horizon; deferred.",
                    )
                )
            else:
                infeasible.append(
                    Infeasible(job_id=job.id, reason="No risk-grid hours fall within [earliest_start, deadline).")
                )
            continue

        blocked_by_moratorium = 0
        no_station_or_cap = 0
        feasible_hours: list[int] = []
        applied_moratoria: list[str] = []

        for i in in_window:
            h = hours[i]
            m_hits = [mid for mid, m in moratoria if m.start <= h < m.end and job.type in m.blocks]
            if m_hits:
                blocked_by_moratorium += 1
                applied_moratoria.extend(m_hits)
                continue
            if _hour_available_mb(i) < max(mb_per_slot, 1e-9) and job.size_mb > 0:
                no_station_or_cap += 1
                continue
            if not vis_stations[i]:
                no_station_or_cap += 1
                continue
            feasible_hours.append(i)

        if len(feasible_hours) < n_hours:
            if hours and win_end_bound > hours[-1] + timedelta(hours=1):
                assignments.append(
                    Assignment(
                        job_id=job.id,
                        action=Action.DEFER,
                        window_start=None,
                        window_end=None,
                        expected_value=job.value * (1.0 - job.max_loss_prob),
                        loss_prob=job.max_loss_prob,
                        risk_value=0.0,
                        constraints_applied=sorted(set(applied_moratoria)) + ["horizon_defer"],
                        rationale=(
                            f"Insufficient open hours in current horizon ({len(feasible_hours)}/{n_hours}); "
                            "deferred to later window before deadline."
                        ),
                    )
                )
                continue
            reasons = []
            if blocked_by_moratorium:
                reasons.append(f"{blocked_by_moratorium}h blocked by moratorium")
            if no_station_or_cap:
                reasons.append(f"{no_station_or_cap}h lacked station visibility/capacity")
            infeasible.append(
                Infeasible(
                    job_id=job.id,
                    reason=f"Need {n_hours}h, only {len(feasible_hours)}h feasible ({'; '.join(reasons) or 'window too short'}).",
                )
            )
            continue

        # 1. Search contiguous windows of length n_hours
        feasible_set = set(feasible_hours)
        best_contig: tuple[float, int] | None = None
        for i in feasible_hours:
            block = list(range(i, i + n_hours))
            if all(b in feasible_set for b in block):
                lp = _loss_prob([risk.r_total[b] for b in block])
                if lp <= job.max_loss_prob and (best_contig is None or lp < best_contig[0]):
                    best_contig = (lp, i)

        if best_contig is not None:
            lp, start_i = best_contig
            chosen = list(range(start_i, start_i + n_hours))
            for b in chosen:
                _consume_hour_mb(b, mb_per_slot)
            w_start = hours[chosen[0]]
            w_end = hours[chosen[-1]] + timedelta(hours=1)
            action = Action.TRANSMIT_NOW if w_start <= as_of + timedelta(hours=1) else Action.HOLD_UNTIL
            constraints = sorted(set(applied_moratoria)) + [
                f"max_loss_prob<={job.max_loss_prob:.2f}",
                "station_visibility",
            ]
            assignments.append(
                Assignment(
                    job_id=job.id,
                    action=action,
                    window_start=w_start,
                    window_end=w_end,
                    expected_value=job.value * (1.0 - lp),
                    loss_prob=lp,
                    risk_value=max(risk.r_total[b] for b in chosen),
                    constraints_applied=constraints,
                    rationale=f"Contiguous {n_hours}h window with lowest loss_prob={lp:.3f}.",
                )
            )
            continue

        # 2. Try split_downlink across lowest-risk feasible hours
        sorted_hrs = sorted(feasible_hours, key=lambda idx: (risk.r_total[idx], idx))
        chosen_split = sorted(sorted_hrs[:n_hours])
        lp_split = _loss_prob([risk.r_total[b] for b in chosen_split])
        if lp_split <= job.max_loss_prob:
            for b in chosen_split:
                _consume_hour_mb(b, mb_per_slot)
            constraints = sorted(set(applied_moratoria)) + [
                f"max_loss_prob<={job.max_loss_prob:.2f}",
                "station_visibility",
            ]
            assignments.append(
                Assignment(
                    job_id=job.id,
                    action=Action.SPLIT_DOWNLINK,
                    window_start=hours[chosen_split[0]],
                    window_end=hours[chosen_split[-1]] + timedelta(hours=1),
                    expected_value=job.value * (1.0 - lp_split),
                    loss_prob=lp_split,
                    risk_value=max(risk.r_total[b] for b in chosen_split),
                    constraints_applied=constraints,
                    rationale=f"Split across {n_hours} lowest-risk feasible hours (loss_prob={lp_split:.3f}).",
                )
            )
            continue

        # 3. Relay (only if configured) or Defer if horizon continues, else Infeasible
        if relay_available:
            assignments.append(
                Assignment(
                    job_id=job.id,
                    action=Action.USE_RELAY,
                    window_start=hours[chosen_split[0]],
                    window_end=hours[chosen_split[-1]] + timedelta(hours=1),
                    expected_value=job.value * (1.0 - job.max_loss_prob),
                    loss_prob=job.max_loss_prob,
                    risk_value=max(risk.r_total[b] for b in chosen_split),
                    constraints_applied=["relay_fallback"],
                    rationale="Direct link exceeded max_loss_prob; routed via relay.",
                )
            )
            continue

        if hours and win_end_bound > hours[-1] + timedelta(hours=1):
            assignments.append(
                Assignment(
                    job_id=job.id,
                    action=Action.DEFER,
                    window_start=None,
                    window_end=None,
                    expected_value=job.value * (1.0 - job.max_loss_prob),
                    loss_prob=job.max_loss_prob,
                    risk_value=max(risk.r_total[b] for b in chosen_split),
                    constraints_applied=["horizon_defer", f"max_loss_prob<={job.max_loss_prob:.2f}"],
                    rationale=f"Best in-horizon loss_prob={lp_split:.3f} > max_loss_prob={job.max_loss_prob:.2f}; deferred.",
                )
            )
        else:
            infeasible.append(
                Infeasible(
                    job_id=job.id,
                    reason=(
                        f"Best feasible {n_hours}h loss_prob={lp_split:.3f} exceeds "
                        f"max_loss_prob={job.max_loss_prob:.3f}."
                    ),
                )
            )

    return SchedulePlan(
        plan_id=plan_id or f"plan_{queue.mission_id}_{as_of.strftime('%Y%m%dT%H%M%SZ')}_s{seed}",
        mission_id=queue.mission_id,
        as_of=as_of,
        seed=seed,
        config_version=risk.config_version,
        assignments=assignments,
        infeasible=infeasible,
    )
