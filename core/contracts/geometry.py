"""GeometrySeries: Person A produces, Person B consumes (API, 3D UI)."""
from __future__ import annotations

from pydantic import model_validator

from .common import Contract, UTCDatetime, Vec3


class ConjunctionWindow(Contract):
    start: UTCDatetime
    end: UTCDatetime
    min_sep_deg: float
    moratorium_start: UTCDatetime | None = None
    moratorium_end: UTCDatetime | None = None

    @model_validator(mode="after")
    def _windows(self) -> "ConjunctionWindow":
        if self.end <= self.start:
            raise ValueError("conjunction window end must be after start")
        if (
            self.moratorium_start is not None
            and self.moratorium_end is not None
            and self.moratorium_end <= self.moratorium_start
        ):
            raise ValueError("moratorium_end must be after moratorium_start")
        return self


class GeometrySeries(Contract):
    mission_id: str
    timestamps: list[UTCDatetime]
    positions_au: dict[str, list[Vec3]]  # body name -> heliocentric position per timestamp
    sep_angle_deg: list[float]
    light_time_s: list[float]
    occluded: list[bool]
    station_visible: dict[str, list[bool]]  # station id -> visibility per timestamp
    conjunction_windows: list[ConjunctionWindow] = []

    @model_validator(mode="after")
    def _lengths(self) -> "GeometrySeries":
        n = len(self.timestamps)
        series = {
            "sep_angle_deg": self.sep_angle_deg,
            "light_time_s": self.light_time_s,
            "occluded": self.occluded,
            **{f"positions_au[{k}]": v for k, v in self.positions_au.items()},
            **{f"station_visible[{k}]": v for k, v in self.station_visible.items()},
        }
        for name, s in series.items():
            if len(s) != n:
                raise ValueError(f"{name} has length {len(s)}, expected {n}")
        return self
