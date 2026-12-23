"""Repository interface and domain records for HELIOS persistence. OWNER: Person B."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Protocol

from pydantic import BaseModel, Field


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


class AuditImmutableError(RuntimeError):
    """Raised when attempting to overwrite or mutate an append-only audit record."""


class ToolCallRecord(BaseModel):
    tool_call_id: str
    plan_id: str | None = None
    tool_name: str
    as_of: str
    inputs: dict[str, Any] = Field(default_factory=dict)
    outputs: dict[str, Any] = Field(default_factory=dict)
    output_hash: str = ""
    status: str = "ok"
    duration_ms: float = 0.0
    created_at: str = Field(default_factory=utc_now_iso)


class PlanRecord(BaseModel):
    plan_id: str
    mission_id: str
    as_of: str
    status: str = "proposed"
    plan_json: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class PlanStatusEventRecord(BaseModel):
    event_id: str
    plan_id: str
    status: str
    actor: str
    reason: str = ""
    created_at: str = Field(default_factory=utc_now_iso)


class ApprovalRecord(BaseModel):
    approval_id: str
    plan_id: str
    decision: str
    approver: str
    comment: str = ""
    acknowledged_risk_ids: list[str] = Field(default_factory=list)
    created_at: str = Field(default_factory=utc_now_iso)


class ReplaySessionRecord(BaseModel):
    session_id: str
    cme_id: str
    as_of: str
    status: str = "active"
    metadata: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class ConfigVersionRecord(BaseModel):
    config_name: str
    version: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class RunRecord(BaseModel):
    run_id: str
    mission_id: str
    as_of: str
    status: str = "queued"
    progress: float = 0.0
    result: dict[str, Any] | None = None
    error: str | None = None
    created_at: str = Field(default_factory=utc_now_iso)
    updated_at: str = Field(default_factory=utc_now_iso)


class RunEventRecord(BaseModel):
    run_id: str
    seq: int
    agent: str
    state: str
    input_hash: str
    output: dict[str, Any] = Field(default_factory=dict)
    tool_call_ids: list[str] = Field(default_factory=list)
    duration_ms: float = 0.0
    created_at: str = Field(default_factory=utc_now_iso)


class EnsembleMetadataRecord(BaseModel):
    ensemble_id: str
    cme_id: str
    target: str
    as_of: str
    n_members: int
    seed: int
    s3_uri: str | None = None
    local_path: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)
    created_at: str = Field(default_factory=utc_now_iso)


class HeliosRepository(Protocol):
    """Backend-agnostic persistence interface (SQLite or DynamoDB)."""

    # Audit: tool_call (write-once)
    def put_tool_call(self, record: ToolCallRecord) -> None: ...
    def get_tool_call(self, tool_call_id: str) -> ToolCallRecord | None: ...
    def list_tool_calls(self, plan_id: str | None = None) -> list[ToolCallRecord]: ...

    # plan
    def put_plan(self, record: PlanRecord) -> None: ...
    def get_plan(self, plan_id: str) -> PlanRecord | None: ...
    def update_plan_status(self, plan_id: str, status: str, updated_at: str) -> None: ...

    # Audit: plan_status_event (write-once)
    def put_plan_status_event(self, record: PlanStatusEventRecord) -> None: ...
    def list_plan_status_events(self, plan_id: str) -> list[PlanStatusEventRecord]: ...

    # Audit: approval (write-once)
    def put_approval(self, record: ApprovalRecord) -> None: ...
    def list_approvals(self, plan_id: str) -> list[ApprovalRecord]: ...

    # replay_session
    def put_replay_session(self, record: ReplaySessionRecord) -> None: ...
    def get_replay_session(self, session_id: str) -> ReplaySessionRecord | None: ...

    # config_version
    def put_config_version(self, record: ConfigVersionRecord) -> None: ...
    def get_config_version(self, config_name: str, version: str | None = None) -> ConfigVersionRecord | None: ...

    # run
    def put_run(self, record: RunRecord) -> None: ...
    def get_run(self, run_id: str) -> RunRecord | None: ...
    def update_run(
        self,
        run_id: str,
        status: str,
        progress: float,
        updated_at: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None: ...

    # Audit: run_event (write-once)
    def put_run_event(self, record: RunEventRecord) -> None: ...
    def list_run_events(self, run_id: str, after_seq: int = 0) -> list[RunEventRecord]: ...

    # ensemble_metadata
    def put_ensemble_metadata(self, record: EnsembleMetadataRecord) -> None: ...
    def get_ensemble_metadata(self, ensemble_id: str) -> EnsembleMetadataRecord | None: ...
