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
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Header, HTTPException, Query
from pydantic import BaseModel, Field

from core.contracts.common import CONTRACT_VERSION
from core.ingestion.loader import _load_unfiltered_dataset, load_dataset
from core.physics.ensemble import dedupe_analyses
from core.physics.geometry import GeometryConfig, compute_geometry_series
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

DEFAULT_SPLITS_PATH = Path("config/splits.json")
MISSIONS = [
    {"mission_id": "mars-demo", "target": "mars"},
    {"mission_id": "earth-demo", "target": "earth"},
    {"mission_id": "moon-demo", "target": "moon"},
]


def _parse_utc_dt(raw: str, field_name: str = "as_of") -> datetime:
    try:
        dt = datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=f"Invalid {field_name} ISO string: {raw!r}") from exc
    if dt.tzinfo is None:
        raise HTTPException(status_code=422, detail=f"{field_name} must be timezone-aware (UTC).")
    return dt.astimezone(timezone.utc)


def _check_splits_guard(dt_utc: datetime, splits_path: Path = DEFAULT_SPLITS_PATH) -> None:
    if os.environ.get("HELIOS_ALLOW_NON_TRAIN", "").strip() == "1":
        return
    if not splits_path.exists():
        return
    splits = json.loads(splits_path.read_text(encoding="utf-8"))
    for split_name in ("test", "holdout"):
        bounds = splits.get(split_name)
        if not bounds:
            continue
        start_dt = datetime.fromisoformat(f"{bounds['start']}T00:00:00+00:00")
        end_dt = datetime.fromisoformat(f"{bounds['end']}T23:59:59.999999+00:00")
        if start_dt <= dt_utc <= end_dt:
            raise HTTPException(
                status_code=403,
                detail=(
                    f"as_of={dt_utc.isoformat()} falls in '{split_name}' split "
                    f"({bounds['start']}..{bounds['end']}). Set HELIOS_ALLOW_NON_TRAIN=1 to override."
                ),
            )


def parse_utc_as_of(raw: str, splits_path: Path = DEFAULT_SPLITS_PATH) -> str:
    """Validate ``as_of`` as UTC-aware ISO-8601 and enforce config/splits.json guard."""
    dt_utc = _parse_utc_dt(raw, "as_of")
    _check_splits_guard(dt_utc, splits_path=splits_path)
    return dt_utc.isoformat()


def _hash_payload(payload: dict[str, Any]) -> str:
    encoded = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _default_snapshot_location() -> tuple[Path, str]:
    env_dir = os.environ.get("HELIOS_SNAPSHOT_DIR")
    env_file = os.environ.get("HELIOS_SNAPSHOT_FILENAME")
    if env_dir:
        d = Path(env_dir)
        f = env_file or ("day1_fixture.json" if (d / "day1_fixture.json").exists() else "donki_snapshot.json")
        return d, f
    train_dir = Path("data/snapshots/train")
    if (train_dir / "donki_snapshot.json").exists():
        return train_dir, "donki_snapshot.json"
    return Path("data/snapshots/day1"), "day1_fixture.json"


class CreatePlanRequest(BaseModel):
    plan_id: str | None = None
    mission_id: str
    as_of: str | None = None
    plan_json: dict[str, Any] = Field(default_factory=dict)


class ApprovalRequest(BaseModel):
    approver: str = "operator"
    comment: str = ""


class CreateRunRequest(BaseModel):
    mission_id: str
    as_of: str | None = None
    cme_id: str | None = None


class CreateReplayRequest(BaseModel):
    session_id: str | None = None
    cme_id: str = "all"
    start_clock: str
    obs_mode: str = "published"
    obs_latency_h: float = 2.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class StepReplayRequest(BaseModel):
    hours: float


class PutConfigRequest(BaseModel):
    version: str
    as_of: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


class CreateEnsembleRequest(BaseModel):
    ensemble_id: str | None = None
    cme_id: str
    target: str = "earth"
    as_of: str | None = None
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

    def _resolve_as_of_and_session(
        as_of: str | None,
        x_replay_session: str | None,
    ) -> tuple[str, ReplaySessionRecord | None]:
        session: ReplaySessionRecord | None = None
        if x_replay_session:
            session = _repo().get_replay_session(x_replay_session)
            if session is None:
                raise HTTPException(status_code=404, detail=f"Replay session {x_replay_session!r} not found.")
        if as_of is not None:
            return parse_utc_as_of(as_of), session
        if session is not None:
            return parse_utc_as_of(session.as_of), session
        raise HTTPException(status_code=422, detail="as_of or replay session required")

    def audited_tool(
        tool_name: str,
        config_version: str = CONTRACT_VERSION,
        plan_id_fn: Callable[[dict[str, Any]], str | None] | None = None,
    ):
        """Decorator that logs a tool_call row (including failures) and wraps the response envelope."""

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

            return _wrapper

        return _decorator

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "contract_version": CONTRACT_VERSION}

    @application.get("/tool_calls")
    def list_tool_calls(plan_id: str | None = Query(default=None)) -> dict[str, Any]:
        items = _repo().list_tool_calls(plan_id=plan_id)
        return {"items": [i.model_dump() for i in items], "count": len(items)}

    @application.get("/missions")
    @audited_tool("list_missions")
    def list_missions(
        as_of: str | None = Query(default=None),
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(as_of, x_replay_session)
        return resolved_as_of, {"missions": MISSIONS}, {}

    @application.get("/cmes")
    @audited_tool("list_cmes")
    def list_cmes(
        as_of: str | None = Query(default=None),
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, session = _resolve_as_of_and_session(as_of, x_replay_session)
        cutoff = _parse_utc_dt(resolved_as_of, "as_of")
        obs_mode = str(session.metadata.get("obs_mode", "published")) if session else "published"
        obs_latency_h = float(session.metadata.get("obs_latency_h", 2.0)) if session else 2.0
        if obs_mode not in ("published", "latency", "idealized"):
            raise HTTPException(status_code=422, detail=f"Invalid obs_mode={obs_mode!r}")

        snap_dir, snap_file = _default_snapshot_location()
        allow_non_train = os.environ.get("HELIOS_ALLOW_NON_TRAIN", "").strip() == "1"
        ds = load_dataset(
            as_of=cutoff,
            snapshot_dir=snap_dir,
            snapshot_filename=snap_file,
            offline=True,
            allow_non_train=allow_non_train,
        )
        deduped = dedupe_analyses(ds.cme_analyses or [], as_of=cutoff)
        latest_by_cme: dict[str, Any] = {}
        for d in deduped:
            cid = d.analysis.associated_cme_id
            if not cid:
                continue
            prev = latest_by_cme.get(cid)
            if prev is None or (
                d.analysis.submission_time is not None
                and (prev.submission_time is None or d.analysis.submission_time > prev.submission_time)
            ):
                latest_by_cme[cid] = d.analysis

        if obs_mode == "published":
            visible_ips = list(ds.ips or [])
        else:
            raw_ds = _load_unfiltered_dataset(snapshot_dir=snap_dir, snapshot_filename=snap_file, offline=True)
            visible_ips = []
            for s in raw_ds.ips or []:
                gate = s.event_time if obs_mode == "idealized" else s.event_time + timedelta(hours=obs_latency_h)
                if gate <= cutoff:
                    visible_ips.append(s)

        ips_by_cme: dict[str, list[dict[str, Any]]] = {}
        for s in visible_ips:
            s_dump = s.model_dump(mode="json")
            for cid in s.linked_events:
                ips_by_cme.setdefault(cid, []).append(s_dump)

        cme_items: list[dict[str, Any]] = []
        for cme in sorted(ds.cmes or [], key=lambda c: c.activity_id):
            cid = cme.activity_id
            lat_a = latest_by_cme.get(cid)
            enlil_estimates = (
                [e.model_dump(mode="json") for e in lat_a.enlil_list] if lat_a is not None else []
            )
            cme_items.append(
                {
                    "activity_id": cid,
                    "start_time": cme.start_time.isoformat(),
                    "submission_time": cme.submission_time.isoformat() if cme.submission_time else None,
                    "latest_analysis": lat_a.model_dump(mode="json") if lat_a is not None else None,
                    "enlil_estimates": enlil_estimates,
                    "linked_shocks": ips_by_cme.get(cid, []),
                }
            )
        return resolved_as_of, {"obs_mode": obs_mode, "cmes": cme_items, "count": len(cme_items)}, {}

    @application.get("/geometry")
    @audited_tool("get_geometry")
    def get_geometry(
        mission: str = Query(...),
        start: str = Query(...),
        end: str = Query(...),
        step_min: int = Query(default=60, ge=1, le=1440),
        as_of: str | None = Query(default=None),
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(as_of, x_replay_session)
        start_dt = _parse_utc_dt(start, "start")
        end_dt = _parse_utc_dt(end, "end")
        if end_dt <= start_dt:
            raise HTTPException(status_code=422, detail="end must be after start")
        try:
            series = compute_geometry_series(mission, start_dt, end_dt, GeometryConfig(step_minutes=step_min))
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Ephemeris unavailable (missing data/ephemeris/de440s.bsp): {exc}",
            ) from exc
        return resolved_as_of, {"geometry": series.model_dump(mode="json")}, {}

    @application.post("/plans")
    @audited_tool("create_plan")
    def create_plan(
        req: CreatePlanRequest,
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(req.as_of, x_replay_session)
        pid = req.plan_id or _new_id("plan")
        now = utc_now_iso()
        rec = PlanRecord(
            plan_id=pid,
            mission_id=req.mission_id,
            as_of=resolved_as_of,
            status="proposed",
            plan_json=req.plan_json,
            created_at=now,
            updated_at=now,
        )
        _repo().put_plan(rec)
        _repo().put_plan_status_event(
            PlanStatusEventRecord(
                event_id=_new_id("evt"),
                plan_id=pid,
                status="proposed",
                actor="planner",
                reason="Plan proposed",
            )
        )
        return resolved_as_of, {"plan": rec.model_dump()}, {"plan_id": pid}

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
    ) -> tuple[str, dict[str, Any], dict[str, Any]]:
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
    def create_run(
        req: CreateRunRequest,
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(req.as_of, x_replay_session)
        run_id = _new_id("run")
        rec = make_run_record(run_id, req.mission_id, resolved_as_of)
        _repo().put_run(rec)
        _worker().submit(run_id, req.mission_id, resolved_as_of, req.model_dump(), _repo())
        return resolved_as_of, {"run_id": run_id, "status": "queued"}, {}

    @application.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        rec = _repo().get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")
        return rec.model_dump()

    @application.post("/replay")
    @audited_tool("create_replay")
    def create_replay(req: CreateReplayRequest) -> dict[str, Any]:
        if req.obs_mode not in ("published", "latency", "idealized"):
            raise HTTPException(status_code=422, detail=f"Invalid obs_mode={req.obs_mode!r}")
        clock = parse_utc_as_of(req.start_clock)
        sid = req.session_id or _new_id("replay")
        meta = {**req.metadata, "obs_mode": req.obs_mode, "obs_latency_h": req.obs_latency_h}
        rec = ReplaySessionRecord(
            session_id=sid,
            cme_id=req.cme_id,
            as_of=clock,
            status="active",
            metadata=meta,
        )
        _repo().put_replay_session(rec)
        return (
            clock,
            {
                "session_id": sid,
                "start_clock": clock,
                "obs_mode": req.obs_mode,
                "obs_latency_h": req.obs_latency_h,
                "replay_session": rec.model_dump(),
            },
            {},
        )

    @application.get("/replay/{session_id}")
    @audited_tool("get_replay")
    def get_replay(session_id: str) -> dict[str, Any]:
        rec = _repo().get_replay_session(session_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Replay session not found")
        return rec.as_of, {"replay_session": rec.model_dump()}, {}

    @application.post("/replay/{session_id}/step")
    @audited_tool("step_replay")
    def step_replay(session_id: str, req: StepReplayRequest) -> dict[str, Any]:
        rec = _repo().get_replay_session(session_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Replay session not found")
        cur_dt = _parse_utc_dt(rec.as_of, "as_of")
        next_dt = cur_dt + timedelta(hours=req.hours)
        _check_splits_guard(next_dt)
        next_iso = next_dt.isoformat()
        updated = rec.model_copy(update={"as_of": next_iso})
        _repo().put_replay_session(updated)
        return next_iso, {"session_id": session_id, "as_of": next_iso, "replay_session": updated.model_dump()}, {}

    @application.put("/config/{config_name}")
    @audited_tool("put_config")
    def put_config(
        config_name: str,
        req: PutConfigRequest,
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(req.as_of, x_replay_session)
        rec = ConfigVersionRecord(config_name=config_name, version=req.version, payload=req.payload)
        _repo().put_config_version(rec)
        return resolved_as_of, {"config": rec.model_dump()}, {}

    @application.get("/config/{config_name}")
    def get_config(config_name: str, version: str | None = Query(default=None)) -> dict[str, Any]:
        rec = _repo().get_config_version(config_name, version=version)
        if rec is None:
            raise HTTPException(status_code=404, detail="Config not found")
        return rec.model_dump()

    @application.post("/ensembles")
    @audited_tool("create_ensemble")
    def create_ensemble(
        req: CreateEnsembleRequest,
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(req.as_of, x_replay_session)
        eid = req.ensemble_id or _new_id("ens")
        rec = EnsembleMetadataRecord(
            ensemble_id=eid,
            cme_id=req.cme_id,
            target=req.target,
            as_of=resolved_as_of,
            n_members=req.n_members,
            seed=req.seed,
            s3_uri=req.s3_uri,
            local_path=req.local_path,
            summary=req.summary,
        )
        _repo().put_ensemble_metadata(rec)
        return resolved_as_of, {"ensemble": rec.model_dump()}, {}

    @application.get("/ensembles/{ensemble_id}")
    def get_ensemble(ensemble_id: str) -> dict[str, Any]:
        rec = _repo().get_ensemble_metadata(ensemble_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Ensemble not found")
        return rec.model_dump()

    return application


app = create_app()


def handler(event: dict[str, Any], context: Any, repo: HeliosRepository | None = None) -> Any:
    """AWS Lambda entrypoint: handles async helios_run_id events (queued only) and HTTP API events."""
    if isinstance(event, dict) and "helios_run_id" in event:
        run_id = str(event["helios_run_id"])
        target_repo = repo or app.state.repo or get_repository()
        run_row = target_repo.get_run(run_id)
        if run_row is None or run_row.status != "queued":
            return {
                "status": "skipped",
                "run_id": run_id,
                "reason": f"run status is {run_row.status if run_row else 'missing'}, expected 'queued'",
            }
        execute_run(
            run_id=run_id,
            mission_id=str(event["mission_id"]),
            as_of=str(event["as_of"]),
            payload=dict(event.get("payload") or {}),
            repo=target_repo,
        )
        return {"status": "ok", "run_id": run_id}

    from mangum import Mangum  # pragma: no cover

    return Mangum(app)(event, context)  # pragma: no cover
