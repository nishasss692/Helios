"""EnsembleSummary: Person A produces, Person B consumes (Forecaster, 3D UI)."""
from __future__ import annotations

from pydantic import Field, model_validator

from .common import Contract, Quantiles, TimeQuantiles, UTCDatetime


class EnsembleSummary(Contract):
    ensemble_id: str
    cme_id: str
    target: str  # e.g. "earth", "mars", or a mission id
    as_of: UTCDatetime
    n: int = Field(gt=0)
    seed: int
    hit_prob: float = Field(ge=0, le=1)
    flank_prob: float = Field(default=0.0, ge=0, le=1)
    quantiles_arrival: TimeQuantiles | None = None  # None when hit_prob == 0
    quantiles_speed_kms: Quantiles | None = None
    ess: float | None = None  # effective sample size after assimilation
    thinned_points_ref: str | None = None  # path/key of the ~500-point array for the 3D UI
    prior_ref: str | None = None  # ensemble_id of the pre-assimilation ensemble
    config_version: str = "unversioned"

    @model_validator(mode="after")
    def _probs_and_arrival(self) -> "EnsembleSummary":
        if self.hit_prob + self.flank_prob > 1.0:
            raise ValueError("hit_prob + flank_prob must be <= 1.0")
        if self.hit_prob == 0.0 and self.quantiles_arrival is not None:
            raise ValueError("quantiles_arrival must be None when hit_prob == 0")
        return self
