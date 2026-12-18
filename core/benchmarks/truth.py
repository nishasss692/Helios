"""Ground-truth degradation mask from geometry + observed IPS shock window. OWNER: Person A."""
from __future__ import annotations

from datetime import datetime, timedelta

from core.contracts import GeometrySeries


def build_truth_mask(
    hours: list[datetime],
    geometry: GeometrySeries,
    obs_shock_time: datetime | None,
    duration_h: float = 24.0,
) -> list[bool]:
    """Return hourly boolean mask: True if hour is occluded, in moratorium, or during shock."""
    moratoria = [
        (cw.moratorium_start, cw.moratorium_end)
        for cw in geometry.conjunction_windows
        if cw.moratorium_start is not None and cw.moratorium_end is not None
    ]
    t0 = geometry.timestamps[0] if geometry.timestamps else None
    step_s = (
        (geometry.timestamps[1] - geometry.timestamps[0]).total_seconds()
        if len(geometry.timestamps) > 1
        else 3600.0
    )

    mask: list[bool] = []
    for h in hours:
        degraded = False
        if t0 is not None:
            idx = min(max(int(round((h - t0).total_seconds() / max(step_s, 1.0))), 0), len(geometry.occluded) - 1)
            if geometry.occluded[idx]:
                degraded = True
        if any(ms <= h < me for ms, me in moratoria):
            degraded = True
        if obs_shock_time is not None:
            if obs_shock_time <= h < obs_shock_time + timedelta(hours=duration_h):
                degraded = True
        mask.append(degraded)
    return mask
