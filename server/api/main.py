"""FastAPI tool layer backed by HeliosRepository (SQLite or DynamoDB). OWNER: Person B."""
from __future__ import annotations

import functools
import hashlib
import hmac
import json
import os
import time
import uuid
from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from core.contracts.common import CONTRACT_VERSION
from server.api.worker import (
    RunWorker,
    execute_run,
    get_run_worker,
    make_run_record,
)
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


def parse_utc_as_of(raw: str) -> str:
    """Validate ``as_of`` as a timezone-aware UTC ISO-8601 string and block 2024+ access."""
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid as_of ISO string: {raw!r}") from exc
    if dt.tzinfo is None:
        raise HTTPException(status_code=422, detail="as_of must be timezone-aware (UTC).")
    dt_utc = dt.astimezone(timezone.utc)
    if dt_utc.year >= 2024:
        raise HTTPException(status_code=403, detail="Reading 2024+ data through the API is disabled.")
    return dt_utc.isoformat()


def _hash_payload(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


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
    as_of: str | None = None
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


def _verify_approver_token(authorization: str | None, x_approver_token: str | None) -> None:
    expected = os.environ.get("HELIOS_APPROVER_TOKEN")
    if not expected:
        raise HTTPException(status_code=503, detail="HELIOS_APPROVER_TOKEN is not configured.")
    presented: str | None = None
    if authorization and authorization.lower().startswith("bearer "):
        presented = authorization[7:].strip()
    elif x_approver_token is not None:
        presented = x_approver_token.strip()
    if not presented:
        raise HTTPException(status_code=401, detail="Missing Authorization Bearer or X-Approver-Token.")
    if not hmac.compare_digest(presented, expected):
        raise HTTPException(status_code=403, detail="Invalid approver token.")


def create_app(
    repo: HeliosRepository | None = None,
    worker: RunWorker | None = None,
) -> FastAPI:
    """Create FastAPI application wired to the configured repository and async run worker."""
    application = FastAPI(title="HELIOS Tool API", version="0.1.0")
    application.state.repo = repo
    application.state.worker = worker

    def _repo() -> HeliosRepository:
        if application.state.repo is None:
            application.state.repo = get_repository()
        return application.state.repo

    def _worker() -> RunWorker:
        if application.state.worker is None:
            application.state.worker = get_run_worker()
        return application.state.worker

    def audited_tool(
        tool_name: str,
        config_version: str = CONTRACT_VERSION,
        plan_id_fn: Callable[[dict[str, Any]], str | None] | None = None,
    ):
        """Decorator that enforces UTC as_of, logs tool_call (including failures), and wraps result envelope."""

        def _decorator(fn: Callable[..., Any]):
            @functools.wraps(fn)
            def _wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
                t0 = time.perf_counter()
                tc_id = _new_id("tc")
                raw_inputs = {
                    k: v.model_dump() if isinstance(v, BaseModel) else v
                    for k, v in kwargs.items()
                    if k not in ("authorization", "x_approver_token")
                }
                as_of_val = "1970-01-01T00:00:00+00:00"
                plan_id_val = plan_id_fn(raw_inputs) if plan_id_fn else None
                try:
                    as_of_val, result, meta = fn(*args, **kwargs)
                    if meta.get("plan_id"):
                        plan_id_val = str(meta["plan_id"])
                    envelope = {
                        "tool_call_id": tc_id,
                        "tool": tool_name,
                        "as_of": as_of_val,
                        "config_version": config_version,
                        "result": result,
                    }
                    _repo().put_tool_call(
                        ToolCallRecord(
                            tool_call_id=tc_id,
                            plan_id=plan_id_val,
                            tool_name=tool_name,
                            as_of=as_of_val,
                            inputs=raw_inputs,
                            outputs=result,
                            output_hash=_hash_payload(result),
                            status="ok",
                            duration_ms=(time.perf_counter() - t0) * 1000.0,
                        )
                    )
                    return envelope
                except Exception as exc:
                    err_out = {"error": str(exc), "status_code": getattr(exc, "status_code", 500)}
                    _repo().put_tool_call(
                        ToolCallRecord(
                            tool_call_id=tc_id,
                            plan_id=plan_id_val,
                            tool_name=tool_name,
                            as_of=as_of_val,
                            inputs=raw_inputs,
                            outputs=err_out,
                            output_hash=_hash_payload(err_out),
                            status="error",
                            duration_ms=(time.perf_counter() - t0) * 1000.0,
                        )
                    )
                    raise

            _wrapper.__annotations__ = {**getattr(fn, "__annotations__", {}), "return": dict[str, Any]}
            return _wrapper

        return _decorator

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "contract_version": CONTRACT_VERSION}

    @application.get("/tool_calls")
    def list_tool_calls(plan_id: str | None = Query(default=None)) -> dict[str, Any]:
        items = _repo().list_tool_calls(plan_id=plan_id)
        return {"items": [i.model_dump() for i in items], "count": len(items)}

    @application.post("/plans")
    @audited_tool("create_plan")
    def create_plan(req: CreatePlanRequest) -> dict[str, Any]:
        as_of = parse_utc_as_of(req.as_of)
        pid = req.plan_id or _new_id("plan")
        now = utc_now_iso()
        rec = PlanRecord(
            plan_id=pid,
            mission_id=req.mission_id,
            as_of=as_of,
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
        return as_of, {"plan": rec.model_dump()}, {"plan_id": pid}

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

    def _decide_plan(
        plan_id: str,
        decision: str,
        req: ApprovalRequest,
        authorization: str | None,
        x_approver_token: str | None,
    ) -> dict[str, Any]:
        _verify_approver_token(authorization, x_approver_token)
        plan = _repo().get_plan(plan_id)
        if plan is None:
            raise HTTPException(status_code=404, detail="Plan not found")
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
        return plan.as_of, {"approval": appr.model_dump(), "status": decision}, {"plan_id": plan_id}

    @application.post("/plans/{plan_id}/approve")
    @audited_tool("plan_approved", plan_id_fn=lambda kw: kw.get("plan_id"))
    def approve_plan(
        plan_id: str,
        req: ApprovalRequest,
        authorization: str | None = Header(default=None),
        x_approver_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        return _decide_plan(plan_id, "approved", req, authorization, x_approver_token)

    @application.post("/plans/{plan_id}/reject")
    @audited_tool("plan_rejected", plan_id_fn=lambda kw: kw.get("plan_id"))
    def reject_plan(
        plan_id: str,
        req: ApprovalRequest,
        authorization: str | None = Header(default=None),
        x_approver_token: str | None = Header(default=None),
    ) -> dict[str, Any]:
        return _decide_plan(plan_id, "rejected", req, authorization, x_approver_token)

    @application.post("/runs", status_code=202)
    @audited_tool("create_run")
    def create_run(req: CreateRunRequest) -> dict[str, Any]:
        as_of = parse_utc_as_of(req.as_of)
        run_id = _new_id("run")
        rec = make_run_record(run_id, req.mission_id, as_of)
        _repo().put_run(rec)
        _worker().submit(run_id, req.mission_id, as_of, req.model_dump(), _repo())
        return as_of, {"run_id": run_id, "status": "queued"}, {}

    @application.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        rec = _repo().get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return rec.model_dump()

    @application.post("/replay")
    @audited_tool("create_replay")
    def create_replay(req: CreateReplayRequest) -> dict[str, Any]:
        as_of = parse_utc_as_of(req.as_of)
        sid = req.session_id or _new_id("replay")
        rec = ReplaySessionRecord(
            session_id=sid,
            cme_id=req.cme_id,
            as_of=as_of,
            status="active",
            metadata=req.metadata,
        )
        _repo().put_replay_session(rec)
        return as_of, {"replay_session": rec.model_dump()}, {}

    @application.get("/replay/{session_id}")
    def get_replay(session_id: str) -> dict[str, Any]:
        rec = _repo().get_replay_session(session_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Replay session not found")
        return rec.model_dump()

    @application.put("/config/{config_name}")
    @audited_tool("put_config")
    def put_config(config_name: str, req: PutConfigRequest) -> dict[str, Any]:
        as_of = parse_utc_as_of(req.as_of) if req.as_of else utc_now_iso()
        rec = ConfigVersionRecord(config_name=config_name, version=req.version, payload=req.payload)
        _repo().put_config_version(rec)
        return as_of, {"config": rec.model_dump()}, {}

    @application.get("/config/{config_name}")
    def get_config(config_name: str, version: str | None = Query(default=None)) -> dict[str, Any]:
        rec = _repo().get_config_version(config_name, version=version)
        if rec is None:
            raise HTTPException(status_code=404, detail="Config not found")
        return rec.model_dump()

    @application.post("/ensembles")
    @audited_tool("create_ensemble")
    def create_ensemble(req: CreateEnsembleRequest) -> dict[str, Any]:
        as_of = parse_utc_as_of(req.as_of)
        eid = req.ensemble_id or _new_id("ens")
        rec = EnsembleMetadataRecord(
            ensemble_id=eid,
            cme_id=req.cme_id,
            target=req.target,
            as_of=as_of,
            n_members=req.n_members,
            seed=req.seed,
            s3_uri=req.s3_uri,
            local_path=req.local_path,
            summary=req.summary,
        )
        _repo().put_ensemble_metadata(rec)
        return as_of, {"ensemble": rec.model_dump()}, {}

    @application.get("/ensembles/{ensemble_id}")
    def get_ensemble(ensemble_id: str) -> dict[str, Any]:
        rec = _repo().get_ensemble_metadata(ensemble_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Ensemble not found")
        return rec.model_dump()

    return application


app = create_app()


def handler(event: dict[str, Any], context: Any, repo: HeliosRepository | None = None) -> Any:
    """AWS Lambda entrypoint: handles async helios_run_id events and HTTP API events."""
    if isinstance(event, dict) and "helios_run_id" in event:
        target_repo = repo or app.state.repo or get_repository()
        execute_run(
            run_id=str(event["helios_run_id"]),
            mission_id=str(event["mission_id"]),
            as_of=str(event["as_of"]),
            payload=dict(event.get("payload") or {}),
            repo=target_repo,
        )
        return {"status": "ok", "run_id": str(event["helios_run_id"])}

    from mangum import Mangum  # pragma: no cover

    return Mangum(app)(event, context)  # pragma: no cover
