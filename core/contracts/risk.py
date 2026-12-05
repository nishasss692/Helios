"""RiskSeries: Person A produces, Person B consumes (Planner, Timeline)."""
from __future__ import annotations

from pydantic import model_validator

from .common import Contract, UTCDatetime


class RiskSeries(Contract):
    mission_id: str
    as_of: UTCDatetime
    config_version: str  # versioned heuristic weights k_i (see docs/ASSUMPTIONS.md)
    hours: list[UTCDatetime]
    r_total: list[float]
    p_geom: list[float]
    p_los_cme: list[float]
    p_local: list[float]
    p_ground: list[float]
    r_total_p05: list[float] | None = None  # optional uncertainty band
    r_total_p95: list[float] | None = None

    @model_validator(mode="after")
    def _check(self) -> "RiskSeries":
        n = len(self.hours)
        for name in ("r_total", "p_geom", "p_los_cme", "p_local", "p_ground", "r_total_p05", "r_total_p95"):
            s = getattr(self, name)
            if s is None:
                continue
            if len(s) != n:
                raise ValueError(f"{name} has length {len(s)}, expected {n}")
            if any(not (0.0 <= x <= 1.0) for x in s):
                raise ValueError(f"{name} values must be probabilities in [0, 1]")
        return self
