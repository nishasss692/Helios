"""JobQueue & Constraints: Person B (UI/API) produces, Person A (scheduler) consumes."""
from __future__ import annotations

from enum import Enum

from pydantic import Field, model_validator

from .common import Contract, UTCDatetime


class JobType(str, Enum):
    CRITICAL_COMMAND = "critical_command"
    SCIENCE_DOWNLINK = "science_downlink"
    ROUTINE_TELEMETRY = "routine_telemetry"


class Job(Contract):
    id: str
    type: JobType
    size_mb: float = Field(ge=0)
    value: float = Field(ge=0)
    earliest_start: UTCDatetime
    deadline: UTCDatetime
    max_loss_prob: float = Field(ge=0, le=1)

    @model_validator(mode="after")
    def _window(self) -> "Job":
        if self.deadline <= self.earliest_start:
            raise ValueError("deadline must be after earliest_start")
        return self


class Moratorium(Contract):
    start: UTCDatetime
    end: UTCDatetime
    reason: str
    blocks: list[JobType] = [JobType.CRITICAL_COMMAND]

    @model_validator(mode="after")
    def _window(self) -> "Moratorium":
        if self.end <= self.start:
            raise ValueError("moratorium end must be after start")
        return self


class StationCapacity(Contract):
    station: str
    start: UTCDatetime
    end: UTCDatetime
    capacity_mb: float = Field(ge=0)

    @model_validator(mode="after")
    def _window(self) -> "StationCapacity":
        if self.end <= self.start:
            raise ValueError("station capacity end must be after start")
        return self


class JobQueueConstraints(Contract):
    mission_id: str
    as_of: UTCDatetime
    jobs: list[Job]
    moratoria: list[Moratorium] = []
    station_capacities: list[StationCapacity] = []
