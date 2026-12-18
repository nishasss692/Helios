"""Seeded synthetic job-queue generator for benchmark evaluations. OWNER: Person A."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import numpy as np

from core.contracts import Job, JobQueueConstraints, JobType


def generate_synthetic_queue(
    mission_id: str,
    as_of: datetime,
    horizon_hours: int = 96,
    seed: int = 0,
) -> JobQueueConstraints:
    """Generate a deterministic, synthetic mission job queue (never real mission data)."""
    if as_of.tzinfo is None:
        raise ValueError("as_of must be UTC-aware")
    t0 = as_of.astimezone(timezone.utc)
    rng = np.random.default_rng(seed)

    jobs = [
        Job(
            id=f"SYNTH-CMD-{seed}",
            type=JobType.CRITICAL_COMMAND,
            size_mb=50.0,
            value=100.0,
            earliest_start=t0 + timedelta(hours=int(rng.integers(0, 6))),
            deadline=t0 + timedelta(hours=min(horizon_hours, int(rng.integers(36, 72)))),
            max_loss_prob=0.05,
        ),
        Job(
            id=f"SYNTH-SCI-1-{seed}",
            type=JobType.SCIENCE_DOWNLINK,
            size_mb=100.0,
            value=float(rng.integers(60, 85)),
            earliest_start=t0 + timedelta(hours=int(rng.integers(4, 18))),
            deadline=t0 + timedelta(hours=horizon_hours),
            max_loss_prob=0.15,
        ),
        Job(
            id=f"SYNTH-SCI-2-{seed}",
            type=JobType.SCIENCE_DOWNLINK,
            size_mb=100.0,
            value=float(rng.integers(50, 75)),
            earliest_start=t0 + timedelta(hours=int(rng.integers(12, 30))),
            deadline=t0 + timedelta(hours=horizon_hours),
            max_loss_prob=0.15,
        ),
        Job(
            id=f"SYNTH-TLM-1-{seed}",
            type=JobType.ROUTINE_TELEMETRY,
            size_mb=50.0,
            value=float(rng.integers(20, 40)),
            earliest_start=t0 + timedelta(hours=int(rng.integers(0, 12))),
            deadline=t0 + timedelta(hours=horizon_hours),
            max_loss_prob=0.30,
        ),
        Job(
            id=f"SYNTH-TLM-2-{seed}",
            type=JobType.ROUTINE_TELEMETRY,
            size_mb=50.0,
            value=float(rng.integers(15, 35)),
            earliest_start=t0 + timedelta(hours=int(rng.integers(18, 40))),
            deadline=t0 + timedelta(hours=horizon_hours),
            max_loss_prob=0.30,
        ),
    ]
    return JobQueueConstraints(mission_id=mission_id, as_of=t0, jobs=jobs)
