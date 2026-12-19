"""FastAPI tool layer backed by HeliosRepository (SQLite or DynamoDB). OWNER: Person B."""
from __future__ import annotations

import os
import time
import uuid
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from core.contracts.common import CONTRACT_VERSION
from server.api.worker import RunWorker, ThreadRunWorker, make_run_record
from server.db import (
    ApprovalRecord,
    ConfigVersionRecord,
    EnsembleMetadataRecord,
    HeliosRepository,
    PlanRecord,
    PlanStatusEventRecord,
    ReplaySessionRecord,
    ToolCallRecord,
    get_repository,
    utc_now_iso,
)


class CreatePlanRequest(BaseModel):
    plan_id: str | None = None
    mission_id: str
    as_of: str
    plan_json: dict[str, Any] = Field(default_factory=dict)


class ApprovalRequest(BaseModel):
    approver: str = "operator"
    comment: str = ""


class CreateRunRequest(BaseModel):
    mission_id: str
    as_of: str
    cme_id: str | None = None


class CreateReplayRequest(BaseModel):
    session_id: str | None = None
    cme_id: str
    as_of: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class PutConfigRequest(BaseModel):
    version: str
    payload: dict[str, Any] = Field(default_factory=dict)


class CreateEnsembleRequest(BaseModel):
    ensemble_id: str | None = None
    cme_id: str
    target: str = "earth"
    as_of: str
    n_members: int = 1000
    seed: int = 0
    s3_uri: str | None = None
    local_path: str | None = None
    summary: dict[str, Any] = Field(default_factory=dict)


def _new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:12]}"


def create_app(
    repo: HeliosRepository | None = None,
    worker: RunWorker | None = None,
) -> FastAPI:
    """Create FastAPI application wired to the configured repository and async run worker."""
    application = FastAPI(title="HELIOS Tool API", version="0.1.0")
    application.state.repo = repo
    application.state.worker = worker or ThreadRunWorker()

    def _repo() -> HeliosRepository:
        if application.state.repo is None:
            application.state.repo = get_repository()
        return application.state.repo

    def _log_tool(tool_name: str, as_of: str, inputs: dict[str, Any], outputs: dict[str, Any], t0: float, plan_id: str | None = None) -> str:
        tc_id = _new_id("tc")
        _repo().put_tool_call(
            ToolCallRecord(
                tool_call_id=tc_id,
                plan_id=plan_id,
                tool_name=tool_name,
                as_of=as_of,
                inputs=inputs,
                outputs=outputs,
                duration_ms=(time.perf_counter() - t0) * 1000.0,
            )
        )
        return tc_id

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "contract_version": CONTRACT_VERSION}

    @application.get("/tool_calls")
    def list_tool_calls(plan_id: str | None = Query(default=None)) -> dict[str, Any]:
        items = _repo().list_tool_calls(plan_id=plan_id)
        return {"items": [i.model_dump() for i in items], "count": len(items)}

    @application.post("/plans")
    def create_plan(req: CreatePlanRequest) -> dict[str, Any]:
        t0 = time.perf_counter()
        pid = req.plan_id or _new_id("plan")
        now = utc_now_iso()
        rec = PlanRecord(
            plan_id=pid,
            mission_id=req.mission_id,
            as_of=req.as_of,
            status="pending",
            plan_json=req.plan_json,
            created_at=now,
            updated_at=now,
        )
        _repo().put_plan(rec)
        _repo().put_plan_status_event(
            PlanStatusEventRecord(
                event_id=_new_id("evt"),
                plan_id=pid,
                status="pending",
                actor="planner",
                reason="Plan created",
            )
        )
        tc_id = _log_tool("create_plan", req.as_of, req.model_dump(), {"plan_id": pid}, t0, plan_id=pid)
        return {"tool_call_id": tc_id, "plan": rec.model_dump()}

    @application.get("/plans/{plan_id}")
    def get_plan(plan_id: str) -> dict[str, Any]:
        rec = _repo().get_plan(plan_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Plan not found")
        events = _repo().list_plan_status_events(plan_id)
        approvals = _repo().list_approvals(plan_id)
        return {
            "plan": rec.model_dump(),
            "status_events": [e.model_dump() for e in events],
            "approvals": [a.model_dump() for a in approvals],
        }

    def _decide_plan(plan_id: str, decision: str, req: ApprovalRequest, token: str | None) -> dict[str, Any]:
        expected = os.environ.get("HELIOS_APPROVER_TOKEN", "dev-approver-token")
        if not token or token != expected:
            raise HTTPException(status_code=401, detail="Invalid or missing X-Approver-Token")
        plan = _repo().get_plan(plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found")
        t0 = time.perf_counter()
        now = utc_now_iso()
        appr = ApprovalRecord(
            approval_id=_new_id("appr"),
            plan_id=plan_id,
            decision=decision,
            approver=req.approver,
            comment=req.comment,
            created_at=now,
        )
        _repo().put_approval(appr)
        _repo().put_plan_status_event(
            PlanStatusEventRecord(
                event_id=_new_id("evt"),
                plan_id=plan_id,
                status=decision,
                actor=req.approver,
                reason=req.comment,
                created_at=now,
            )
        )
        _repo().update_plan_status(plan_id, status=decision, updated_at=now)
        tc_id = _log_tool(
            f"plan_{decision}",
            plan.as_of,
            {"plan_id": plan_id, "approver": req.approver},
            {"decision": decision},
            t0,
            plan_id=plan_id,
        )
        return {"tool_call_id": tc_id, "approval": appr.model_dump(), "status": decision}

    @application.post("/plans/{plan_id}/approve")
    def approve_plan(
        plan_id: str,
        req: ApprovalRequest,
        x_approver_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        return _decide_plan(plan_id, "approved", req, x_approver_token)

    @application.post("/plans/{plan_id}/reject")
    def reject_plan(
        plan_id: str,
        req: ApprovalRequest,
        x_approver_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        return _decide_plan(plan_id, "rejected", req, x_approver_token)

    @application.post("/runs", status_code=202)
    def create_run(req: CreateRunRequest) -> dict[str, Any]:
        t0 = time.perf_counter()
        run_id = _new_id("run")
        rec = make_run_record(run_id, req.mission_id, req.as_of)
        _repo().put_run(rec)
        application.state.worker.submit(run_id, req.mission_id, req.as_of, req.model_dump(), _repo())
        tc_id = _log_tool("create_run", req.as_of, req.model_dump(), {"run_id": run_id, "status": "queued"}, t0)
        return {"tool_call_id": tc_id, "run_id": run_id, "status": "queued"}

    @application.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        rec = _repo().get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return rec.model_dump()

    @application.post("/replay")
    def create_replay(req: CreateReplayRequest) -> dict[str, Any]:
        t0 = time.perf_counter()
        sid = req.session_id or _new_id("replay")
        rec = ReplaySessionRecord(
            session_id=sid,
            cme_id=req.cme_id,
            as_of=req.as_of,
            status="active",
            metadata=req.metadata,
        )
        _repo().put_replay_session(rec)
        tc_id = _log_tool("create_replay", req.as_of, req.model_dump(), {"session_id": sid}, t0)
        return {"tool_call_id": tc_id, "replay_session": rec.model_dump()}

    @application.get("/replay/{session_id}")
    def get_replay(session_id: str) -> dict[str, Any]:
        rec = _repo().get_replay_session(session_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Replay session not found")
        return rec.model_dump()

    @application.put("/config/{config_name}")
    def put_config(config_name: str, req: PutConfigRequest) -> dict[str, Any]:
        t0 = time.perf_counter()
        rec = ConfigVersionRecord(config_name=config_name, version=req.version, payload=req.payload)
        _repo().put_config_version(rec)
        tc_id = _log_tool("put_config", rec.created_at, {"config_name": config_name, "version": req.version}, {"ok": True}, t0)
        return {"tool_call_id": tc_id, "config": rec.model_dump()}

    @application.get("/config/{config_name}")
    def get_config(config_name: str, version: str | None = Query(default=None)) -> dict[str, Any]:
        rec = _repo().get_config_version(config_name, version=version)
        if rec is None:
            raise HTTPException(status_code=404, detail="Config not found")
        return rec.model_dump()

    @application.post("/ensembles")
    def create_ensemble(req: CreateEnsembleRequest) -> dict[str, Any]:
        t0 = time.perf_counter()
        eid = req.ensemble_id or _new_id("ens")
        rec = EnsembleMetadataRecord(
            ensemble_id=eid,
            cme_id=req.cme_id,
            target=req.target,
            as_of=req.as_of,
            n_members=req.n_members,
            seed=req.seed,
            s3_uri=req.s3_uri,
            local_path=req.local_path,
            summary=req.summary,
        )
        _repo().put_ensemble_metadata(rec)
        tc_id = _log_tool("create_ensemble", req.as_of, req.model_dump(), {"ensemble_id": eid}, t0)
        return {"tool_call_id": tc_id, "ensemble": rec.model_dump()}

    @application.get("/ensembles/{ensemble_id}")
    def get_ensemble(ensemble_id: str) -> dict[str, Any]:
        rec = _repo().get_ensemble_metadata(ensemble_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Ensemble not found")
        return rec.model_dump()

    return application


app = create_app()

try:  # pragma: no cover - Lambda entrypoint when mangum is installed
    from mangum import Mangum

    handler = Mangum(app)
except ImportError:  # pragma: no cover
    handler = None
