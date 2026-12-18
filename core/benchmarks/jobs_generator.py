"""Seeded synthetic job-queue generator for benchmark evaluations. OWNER: Person A."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from core.contracts import Job, JobQueueConstraints, JobType


def generate_synthetic_queue(
    mission_id: str,
    as_of: datetime,
    horizon_hours: int = 120,
    seed: int = 0,
    arrival_anchor_h: float = 48.0,
) -> JobQueueConstraints:
    """Generate a deterministic, discriminating synthetic job queue straddling ``arrival_anchor_h``."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be UTC-aware")
    t0 = as_of.astimezone(timezone.utc)
    rng = np.random.default_rng(seed)
    anchor = max(12.0, min(float(arrival_anchor_h), float(horizon_hours - 36)))

    def _win(offset_lo: int, offset_hi: int, dur_lo: int, dur_hi: int) -> tuple[datetime, datetime]:
        s_h = max(0, min(int(round(anchor)) + int(rng.integers(offset_lo, offset_hi + 1)), horizon_hours - 6))
        d_h = min(horizon_hours, s_h + int(rng.integers(dur_lo, dur_hi + 1)))
        if d_h <= s_h:
            d_h = min(horizon_hours, s_h + 2)
        return t0 + timedelta(hours=s_h), t0 + timedelta(hours=d_h)

    cmd_s, cmd_d = _win(-6, 2, 10, 18)       # tight deadline straddling arrival
    sci1_s, sci1_d = _win(-4, 6, 16, 24)     # tight science downlink
    sci2_s, sci2_d = _win(-6, 4, 36, 48)     # flexible science downlink (can hold past storm)
    tlm1_s, tlm1_d = _win(0, 12, 24, 36)     # routine telemetry
    tlm2_s, tlm2_d = _win(4, 18, 28, 42)     # routine telemetry

    jobs = [
        Job(
            id=f"SYNTH-CMD-{seed}",
            type=JobType.CRITICAL_COMMAND,
            size_mb=50.0,
            value=100.0,
            earliest_start=cmd_s,
            deadline=cmd_d,
            max_loss_prob=0.05,
        ),
        Job(
            id=f"SYNTH-SCI-1-{seed}",
            type=JobType.SCIENCE_DOWNLINK,
            size_mb=100.0,
            value=float(rng.integers(60, 85)),
            earliest_start=sci1_s,
            deadline=sci1_d,
            max_loss_prob=0.15,
        ),
        Job(
            id=f"SYNTH-SCI-2-{seed}",
            type=JobType.SCIENCE_DOWNLINK,
            size_mb=100.0,
            value=float(rng.integers(50, 75)),
            earliest_start=sci2_s,
            deadline=sci2_d,
            max_loss_prob=0.15,
        ),
        Job(
            id=f"SYNTH-TLM-1-{seed}",
            type=JobType.ROUTINE_TELEMETRY,
            size_mb=50.0,
            value=float(rng.integers(20, 40)),
            earliest_start=tlm1_s,
            deadline=tlm1_d,
            max_loss_prob=0.30,
        ),
        Job(
            id=f"SYNTH-TLM-2-{seed}",
            type=JobType.ROUTINE_TELEMETRY,
            size_mb=50.0,
            value=float(rng.integers(15, 35)),
            earliest_start=tlm2_s,
            deadline=tlm2_d,
            max_loss_prob=0.30,
        ),
    ]
    return JobQueueConstraints(mission_id=mission_id, as_of=t0, jobs=jobs)
