"""Shared primitives for all HELIOS contracts."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated

from pydantic import AfterValidator, BaseModel, ConfigDict, model_validator

CONTRACT_VERSION = "0.1.1"  # bump on ANY schema change; both devs review (see docs/CONTRACTS.md)


def _require_utc(v: datetime) -> datetime:
    if v.tzinfo is None:
        raise ValueError("datetime must be timezone-aware (UTC). Naive datetimes are rejected.")
    return v.astimezone(timezone.utc)


UTCDatetime = Annotated[datetime, AfterValidator(_require_utc)]
Vec3 = tuple[float, float, float]


class Contract(BaseModel):
    """Base class: strict, no unknown fields."""

    model_config = ConfigDict(extra="forbid")


class Quantiles(Contract):
    p05: float
    p25: float
    p50: float
    p75: float
    p95: float

    @model_validator(mode="after")
    def _monotone(self) -> "Quantiles":
        vals = [self.p05, self.p25, self.p50, self.p75, self.p95]
        if any(b < a for a, b in zip(vals, vals[1:], strict=False)):
            raise ValueError("quantiles must be non-decreasing")
        return self


class TimeQuantiles(Contract):
    p05: UTCDatetime
    p25: UTCDatetime
    p50: UTCDatetime
    p75: UTCDatetime
    p95: UTCDatetime

    @model_validator(mode="after")
    def _monotone(self) -> "TimeQuantiles":
        vals = [self.p05, self.p25, self.p50, self.p75, self.p95]
        if any(b < a for a, b in zip(vals, vals[1:], strict=False)):
            raise ValueError("quantiles must be non-decreasing")
        return self
