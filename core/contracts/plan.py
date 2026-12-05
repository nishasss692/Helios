"""SchedulePlan: Person A produces, Person B consumes (Verifier, UI)."""
from __future__ import annotations

from enum import Enum

from pydantic import Field, model_validator

from .common import Contract, UTCDatetime


class Action(str, Enum):
    TRANSMIT_NOW = "transmit_now"
    HOLD_UNTIL = "hold_until"
    SPLIT_DOWNLINK = "split_downlink"
    USE_RELAY = "use_relay"
    DEFER = "defer"


class Assignment(Contract):
    job_id: str
    action: Action
    window_start: UTCDatetime | None = None
    window_end: UTCDatetime | None = None
    expected_value: float = Field(ge=0)
    loss_prob: float = Field(ge=0, le=1)
    risk_value: float = Field(ge=0, le=1)  # SCH2: risk used for this decision
    constraints_applied: list[str] = []  # SCH2: constraint ids in force
    rationale: str

    @model_validator(mode="after")
    def _window(self) -> "Assignment":
        if (
            self.window_start is not None
            and self.window_end is not None
            and self.window_end < self.window_start
        ):
            raise ValueError("window_end must be >= window_start")
        return self


class Infeasible(Contract):
    job_id: str
    reason: str  # human-readable, never a silent drop (SCH3)


class SchedulePlan(Contract):
    plan_id: str
    mission_id: str
    as_of: UTCDatetime
    seed: int
    config_version: str
    assignments: list[Assignment]
    infeasible: list[Infeasible] = []
