"""FastAPI tool layer backed by HeliosRepository (SQLite or DynamoDB). OWNER: Person B."""
from __future__ import annotations

import contextvars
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

import numpy as np
from fastapi import FastAPI, Header, HTTPException, Query
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from core.benchmarks.calibration import apply_spread_inflation
from core.contracts import JobQueueConstraints, SchedulePlan
from core.contracts.common import CONTRACT_VERSION
from core.ingestion.loader import _load_unfiltered_dataset, load_dataset
from core.ingestion.normalize import CMEAnalysis
from core.physics.dbm import AU_KM, position_km
from core.physics.ensemble import assimilate_shock, dedupe_analyses, run_cme_ensemble
from core.physics.geometry import GeometryConfig, body_states, compute_geometry_series, earth_link_geometry
from core.risk_scheduler import EnsembleRiskInput, RiskConfig, compute_hourly_risk, schedule_jobs
from server.api.artifacts import (
    artifacts_dir,
    build_ensemble_config,
    load_npz_arrays,
    plan_diff_summary,
    resolve_target_body_name,
    safe_stem,
    save_npz_artifact,
)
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
DEFAULT_RISK_CONFIG_PATH = Path("config/risk_weights_v0.json")
MISSIONS = [
    {"mission_id": "mars-demo", "target": "mars"},
    {"mission_id": "earth-demo", "target": "earth"},
    {"mission_id": "moon-demo", "target": "moon"},
]
_CURRENT_TC_ID: contextvars.ContextVar[str] = contextvars.ContextVar("_CURRENT_TC_ID", default="")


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


def _compute_mission_geometry(mission: str, start_dt: datetime, end_dt: datetime, step_min: int = 60):
    cfg = GeometryConfig(step_minutes=step_min)
    if "earth" in mission.strip().lower():
        return earth_link_geometry(start_dt, end_dt, config=cfg, mission_id=mission)
    return compute_geometry_series(mission, start_dt, end_dt, cfg)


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


class CreateEnsembleRequest(BaseModel):
    cme_id: str
    target: str = "earth"
    n: int = Field(default=5000, ge=10, le=20000)
    seed: int = 0
    priors_version: str = "priors-v1.1"
    obs_mode: str | None = None
    as_of: str | None = None


class AssimilateRequest(BaseModel):
    observation_ips_id: str
    obs_mode: str = "published"
    obs_latency_h: float = 2.0
    seed: int = 0
    as_of: str | None = None


class CreatePlanRequest(BaseModel):
    queue: JobQueueConstraints
    ensemble_ids: list[str] = Field(default_factory=list)
    risk_aversion: float = 0.25
    seed: int = 0
    frozen_plan_id: str | None = None
    disturbance_duration_h: float = 24.0
    margin_h: float = 0.0
    as_of: str | None = None


class ApprovalRequest(BaseModel):
    approver: str = "operator"
    comment: str = ""
    acknowledged_risk_ids: list[str] = Field(default_factory=list)


class CreateRunRequest(BaseModel):
    mission_id: str = "earth-demo"
    trigger: str = "auto"
    replay_session: str | None = None
    job_queue: dict[str, Any] | None = None
    as_of: str | None = None
    cme_id: str | None = None
    frozen_plan_id: str | None = None


class CreateReplayRequest(BaseModel):
    session_id: str | None = None
    cme_id: str = "all"
    start_clock: str
    obs_mode: str = "published"
    obs_latency_h: float = 2.0
    metadata: dict[str, Any] = Field(default_factory=dict)


class StepReplayRequest(BaseModel):
    hours: float


class SeekReplayRequest(BaseModel):
    clock: str


class PutConfigRequest(BaseModel):
    version: str
    as_of: str | None = None
    payload: dict[str, Any] = Field(default_factory=dict)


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
        default_config_version: str = CONTRACT_VERSION,
        plan_id_fn: Callable[[dict[str, Any]], str | None] | None = None,
    ):
        """Decorator that logs a tool_call row (including failures) and wraps the response envelope."""

        def _decorator(fn: Callable[..., Any]):
            @functools.wraps(fn)
            def _wrapper(*args: Any, **kwargs: Any) -> dict[str, Any]:
                t0 = time.perf_counter()
                tc_id = _new_id("tc")
                token = _CURRENT_TC_ID.set(tc_id)
                raw_inputs = {
                    k: v.model_dump(mode="json") if isinstance(v, BaseModel) else v
                    for k, v in kwargs.items()
                    if k not in ("authorization", "x_approver_token")
                }
                as_of_val = "1970-01-01T00:00:00+00:00"
                plan_id_val = plan_id_fn(raw_inputs) if plan_id_fn else None
                try:
                    as_of_val, result, meta = fn(*args, **kwargs)
                    if meta.get("plan_id"):
                        plan_id_val = str(meta["plan_id"])
                    cfg_ver = str(meta.get("config_version", default_config_version))
                    envelope = {
                        "tool_call_id": tc_id,
                        "tool": tool_name,
                        "as_of": as_of_val,
                        "config_version": cfg_ver,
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
                finally:
                    _CURRENT_TC_ID.reset(token)

            return _wrapper

        return _decorator

    def _load_ensemble_inputs(ensemble_ids: list[str], cutoff: datetime) -> tuple[list[EnsembleRiskInput], list[str]]:
        ens_inputs: list[EnsembleRiskInput] = []
        source_tc_ids: list[str] = []
        for eid in ensemble_ids:
            meta = _repo().get_ensemble_metadata(eid)
            if meta is None:
                raise HTTPException(status_code=404, detail=f"Ensemble {eid!r} not found.")
            summary_dict = meta.summary.get("ensemble_summary", meta.summary)
            from core.contracts import EnsembleSummary

            ens_sum = EnsembleSummary.model_validate(summary_dict)
            if ens_sum.as_of > cutoff:
                raise HTTPException(
                    status_code=409,
                    detail=f"Ensemble {eid} has as_of={ens_sum.as_of.isoformat()} > query as_of={cutoff.isoformat()}.",
                )
            arrays = load_npz_arrays(meta.local_path, meta.s3_uri, eid)
            k_infl = float(meta.summary.get("k_infl", 1.0))
            if k_infl != 1.0 and "arrival_hours" in arrays:
                arrays["arrival_hours"] = apply_spread_inflation(arrays["arrival_hours"], k_infl)
            analysis_dict = meta.summary.get("analysis")
            analysis = CMEAnalysis.model_validate(analysis_dict) if analysis_dict else None
            ens_inputs.append(EnsembleRiskInput(summary=ens_sum, arrays=arrays, analysis=analysis))
            for tid in meta.summary.get("source_tool_call_ids", []):
                if tid not in source_tc_ids:
                    source_tc_ids.append(tid)
        return ens_inputs, source_tc_ids

    @application.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok", "contract_version": CONTRACT_VERSION}

    @application.get("/tool_calls")
    def list_tool_calls(plan_id: str | None = Query(default=None)) -> dict[str, Any]:
        direct = _repo().list_tool_calls(plan_id=plan_id)
        by_id = {tc.tool_call_id: tc for tc in direct}
        if plan_id is not None:
            plan = _repo().get_plan(plan_id)
            if plan is not None:
                for tid in plan.plan_json.get("source_tool_call_ids", []):
                    if tid not in by_id:
                        tc = _repo().get_tool_call(tid)
                        if tc is not None:
                            by_id[tid] = tc
        ordered = sorted(by_id.values(), key=lambda t: t.created_at)
        return {"items": [i.model_dump() for i in ordered], "count": len(ordered)}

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
            visible_ips = [
                s
                for s in (raw_ds.ips or [])
                if (s.event_time if obs_mode == "idealized" else s.event_time + timedelta(hours=obs_latency_h)) <= cutoff
            ]

        ips_by_cme: dict[str, list[dict[str, Any]]] = {}
        for s in visible_ips:
            s_dump = s.model_dump(mode="json")
            for cid in s.linked_events:
                ips_by_cme.setdefault(cid, []).append(s_dump)

        cme_items: list[dict[str, Any]] = []
        for cme in sorted(ds.cmes or [], key=lambda c: c.activity_id):
            cid = cme.activity_id
            lat_a = latest_by_cme.get(cid)
            enlil_estimates = [e.model_dump(mode="json") for e in lat_a.enlil_list] if lat_a is not None else []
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
            series = _compute_mission_geometry(mission, start_dt, end_dt, step_min=step_min)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Ephemeris unavailable (missing data/ephemeris/de440s.bsp): {exc}",
            ) from exc
        return resolved_as_of, {"geometry": series.model_dump(mode="json")}, {}

    @application.get("/bodies/state")
    @audited_tool("get_bodies_state")
    def get_bodies_state(
        as_of: str | None = Query(default=None),
        bodies: str = Query(default="sun,earth,mars,moon"),
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(as_of, x_replay_session)
        cutoff = _parse_utc_dt(resolved_as_of, "as_of")
        body_tuple = tuple(b.strip() for b in bodies.split(",") if b.strip())
        try:
            state = body_states(cutoff, bodies=body_tuple)
        except KeyError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=503,
                detail=f"Ephemeris unavailable (missing data/ephemeris/de440s.bsp): {exc}",
            ) from exc
        return resolved_as_of, state, {}

    @application.post("/ensembles")
    @audited_tool("create_ensemble")
    def create_ensemble(
        req: CreateEnsembleRequest,
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(req.as_of, x_replay_session)
        cutoff = _parse_utc_dt(resolved_as_of, "as_of")
        snap_dir, snap_file = _default_snapshot_location()
        allow_non_train = os.environ.get("HELIOS_ALLOW_NON_TRAIN", "").strip() == "1"
        ds = load_dataset(
            as_of=cutoff,
            snapshot_dir=snap_dir,
            snapshot_filename=snap_file,
            offline=True,
            allow_non_train=allow_non_train,
        )
        cme = next((c for c in (ds.cmes or []) if c.activity_id == req.cme_id), None)
        if cme is None:
            raise HTTPException(status_code=404, detail=f"CME {req.cme_id!r} not visible at as_of={resolved_as_of}.")

        deduped = [
            d.analysis
            for d in dedupe_analyses(ds.cme_analyses or [], as_of=cutoff)
            if d.analysis.associated_cme_id == req.cme_id
            and d.analysis.time21_5 is not None
            and d.analysis.speed is not None
            and d.analysis.longitude is not None
            and d.analysis.latitude is not None
            and d.analysis.half_angle is not None
        ]
        if not deduped:
            raise HTTPException(status_code=404, detail=f"No usable CMEAnalysis for {req.cme_id!r} at {resolved_as_of}.")
        latest = sorted(deduped, key=lambda a: a.submission_time or a.time21_5)[-1]  # type: ignore[arg-type, return-value]
        analysis_id = f"{req.cme_id}:{latest.submission_time.isoformat() if latest.submission_time else 'none'}"

        ens_cfg, k_infl = build_ensemble_config(req.priors_version)
        target_body = resolve_target_body_name(req.target)
        key_payload = {
            "cme_id": req.cme_id,
            "analysis_id": analysis_id,
            "target": target_body,
            "n": req.n,
            "seed": req.seed,
            "priors_version": req.priors_version,
            "as_of": resolved_as_of,
            "config_version": ens_cfg.config_version,
        }
        ensemble_id = "ens_" + _hash_payload(key_payload)[:16]

        existing = _repo().get_ensemble_metadata(ensemble_id)
        if existing is not None and (
            (existing.local_path and Path(existing.local_path).exists()) or existing.s3_uri
        ):
            cached_summary = existing.summary.get("ensemble_summary", existing.summary)
            return resolved_as_of, {"ensemble": cached_summary, "cached": True}, {"config_version": ens_cfg.config_version}

        try:
            summary, _ = run_cme_ensemble(
                latest,
                target=target_body,
                as_of=cutoff,
                n=req.n,
                seed=req.seed,
                config=ens_cfg,
                ensemble_id=ensemble_id,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"Ephemeris unavailable: {exc}") from exc

        npz_path = artifacts_dir() / f"{safe_stem(ensemble_id)}.npz"
        local_str, s3_uri = save_npz_artifact(ensemble_id, npz_path)
        tc_id = _CURRENT_TC_ID.get()
        rec = EnsembleMetadataRecord(
            ensemble_id=ensemble_id,
            cme_id=req.cme_id,
            target=target_body,
            as_of=resolved_as_of,
            n_members=req.n,
            seed=req.seed,
            s3_uri=s3_uri,
            local_path=local_str,
            summary={
                "ensemble_summary": summary.model_dump(mode="json"),
                "analysis": latest.model_dump(mode="json"),
                "k_infl": k_infl,
                "priors_version": req.priors_version,
                "source_tool_call_ids": [tc_id] if tc_id else [],
            },
        )
        _repo().put_ensemble_metadata(rec)
        return resolved_as_of, {"ensemble": summary.model_dump(mode="json"), "cached": False}, {"config_version": ens_cfg.config_version}

    @application.get("/ensembles/{ensemble_id}/track")
    @audited_tool("get_ensemble_track")
    def get_ensemble_track(
        ensemble_id: str,
        step_h: float = Query(default=2.0, gt=0.0, le=24.0),
        as_of: str | None = Query(default=None),
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(as_of, x_replay_session)
        meta = _repo().get_ensemble_metadata(ensemble_id)
        if meta is None:
            raise HTTPException(status_code=404, detail=f"Ensemble {ensemble_id!r} not found.")
        arrays = load_npz_arrays(meta.local_path, meta.s3_uri, ensemble_id)
        analysis = CMEAnalysis.model_validate(meta.summary["analysis"])
        t_ref = analysis.time21_5
        if t_ref is None:
            raise HTTPException(status_code=422, detail="Ensemble analysis missing time21_5.")
        t_ref = t_ref.astimezone(timezone.utc)
        v0 = arrays["v0"]
        w = arrays["w"]
        gamma = arrays["gamma"]
        arrival_h = arrays["arrival_hours"]
        max_h = float(np.nanpercentile(arrival_h, 95))
        max_h = min(max(max_h, step_h), 240.0)
        n_steps = int(max_h // step_h) + 1
        track: list[dict[str, Any]] = []
        for k in range(n_steps + 1):
            t_h = min(k * step_h, max_h)
            r_au = position_km(t_h * 3600.0, v0, w, gamma) / AU_KM
            track.append(
                {
                    "t_h": round(t_h, 4),
                    "time": (t_ref + timedelta(hours=t_h)).isoformat(),
                    "r_p05_au": round(float(np.percentile(r_au, 5)), 5),
                    "r_p50_au": round(float(np.percentile(r_au, 50)), 5),
                    "r_p95_au": round(float(np.percentile(r_au, 95)), 5),
                }
            )
            if t_h >= max_h:
                break
        return (
            resolved_as_of,
            {
                "ensemble_id": ensemble_id,
                "cme_id": meta.cme_id,
                "target": meta.target,
                "launch_time": t_ref.isoformat(),
                "direction": {
                    "lon_deg": analysis.longitude,
                    "lat_deg": analysis.latitude,
                    "half_angle_deg": analysis.half_angle,
                },
                "step_h": step_h,
                "track": track,
            },
            {},
        )

    @application.get("/ensembles/{ensemble_id}/points")
    @audited_tool("get_ensemble_points")
    def get_ensemble_points(
        ensemble_id: str,
        n: int = Query(default=500, ge=1, le=5000),
        as_of: str | None = Query(default=None),
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(as_of, x_replay_session)
        meta = _repo().get_ensemble_metadata(ensemble_id)
        if meta is None:
            raise HTTPException(status_code=404, detail=f"Ensemble {ensemble_id!r} not found.")
        arrays = load_npz_arrays(meta.local_path, meta.s3_uri, ensemble_id)
        analysis = CMEAnalysis.model_validate(meta.summary["analysis"])
        t_ref = analysis.time21_5
        if t_ref is None:
            raise HTTPException(status_code=422, detail="Ensemble analysis missing time21_5.")
        t_ref = t_ref.astimezone(timezone.utc)
        total = int(len(arrays["v0"]))
        count = min(n, total)
        idx = np.linspace(0, total - 1, count, dtype=int)
        points = []
        for i in idx:
            ii = int(i)
            arr_h = float(arrays["arrival_hours"][ii])
            points.append(
                {
                    "index": ii,
                    "arrival_hours": round(arr_h, 4),
                    "arrival_time": (t_ref + timedelta(hours=arr_h)).isoformat(),
                    "arrival_speed_kms": round(float(arrays["arrival_speed_kms"][ii]), 2),
                    "v0_kms": round(float(arrays["v0"][ii]), 2),
                    "w_kms": round(float(arrays["w"][ii]), 2),
                    "gamma_1_per_km": float(arrays["gamma"][ii]),
                    "cme_lon_deg": round(
                        float(arrays["cme_lon_deg"][ii]) if "cme_lon_deg" in arrays else float(analysis.longitude or 0.0),
                        2,
                    ),
                    "cme_lat_deg": round(
                        float(arrays["cme_lat_deg"][ii]) if "cme_lat_deg" in arrays else float(analysis.latitude or 0.0),
                        2,
                    ),
                    "half_angle_deg": round(
                        float(arrays["half_angle_deg"][ii])
                        if "half_angle_deg" in arrays
                        else float(analysis.half_angle or 0.0),
                        2,
                    ),
                    "is_hit": bool(arrays["is_hit"][ii]) if "is_hit" in arrays else True,
                    "is_flank": bool(arrays["is_flank"][ii]) if "is_flank" in arrays else False,
                }
            )
        return (
            resolved_as_of,
            {
                "ensemble_id": ensemble_id,
                "count": len(points),
                "total_members": total,
                "points": points,
            },
            {},
        )

    @application.post("/ensembles/{ensemble_id}/assimilate")
    @audited_tool("assimilate_ensemble")
    def assimilate_ensemble(
        ensemble_id: str,
        req: AssimilateRequest,
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, session = _resolve_as_of_and_session(req.as_of, x_replay_session)
        cutoff = _parse_utc_dt(resolved_as_of, "as_of")
        obs_mode = req.obs_mode or (str(session.metadata.get("obs_mode", "published")) if session else "published")
        obs_latency_h = req.obs_latency_h

        prior_meta = _repo().get_ensemble_metadata(ensemble_id)
        if prior_meta is None:
            raise HTTPException(status_code=404, detail=f"Prior ensemble {ensemble_id!r} not found.")

        from core.contracts import EnsembleSummary

        prior_summary = EnsembleSummary.model_validate(prior_meta.summary["ensemble_summary"])
        analysis = CMEAnalysis.model_validate(prior_meta.summary["analysis"])
        prior_arrays = load_npz_arrays(prior_meta.local_path, prior_meta.s3_uri, ensemble_id)

        snap_dir, snap_file = _default_snapshot_location()
        raw_ds = _load_unfiltered_dataset(snapshot_dir=snap_dir, snapshot_filename=snap_file, offline=True)
        ips = next((s for s in (raw_ds.ips or []) if s.activity_id == req.observation_ips_id), None)
        if ips is None:
            raise HTTPException(status_code=404, detail=f"IPS {req.observation_ips_id!r} not found.")

        if obs_mode == "published":
            gate = ips.submission_time
        elif obs_mode == "latency":
            gate = ips.event_time + timedelta(hours=obs_latency_h)
        elif obs_mode == "idealized":
            gate = ips.event_time
        else:
            raise HTTPException(status_code=422, detail=f"Unsupported obs_mode={obs_mode!r}")

        if gate is None or gate > cutoff:
            raise HTTPException(
                status_code=409,
                detail={
                    "message": f"IPS {ips.activity_id} is not usable at {resolved_as_of} under obs_mode={obs_mode!r}.",
                    "usable_at": gate.isoformat() if gate else None,
                },
            )

        priors_ver = str(prior_meta.summary.get("priors_version", "priors-v1.1"))
        ens_cfg, k_infl = build_ensemble_config(priors_ver)
        post_key = {
            "prior_id": ensemble_id,
            "observation_ips_id": req.observation_ips_id,
            "obs_mode": obs_mode,
            "obs_latency_h": obs_latency_h,
            "obs_sigma_h": ens_cfg.obs_sigma_h,
            "seed": req.seed,
        }
        post_id = "ens_" + _hash_payload(post_key)[:16]
        try:
            posterior, outcome = assimilate_shock(
                prior_summary=prior_summary,
                prior_arrays=prior_arrays,
                analysis=analysis,
                ips=ips,
                as_of=cutoff,
                obs_mode=obs_mode,  # type: ignore[arg-type]
                obs_latency_h=obs_latency_h,
                seed=req.seed,
                config=ens_cfg,
            )
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"Ephemeris unavailable: {exc}") from exc

        raw_post_npz = artifacts_dir() / f"{safe_stem(posterior.ensemble_id)}.npz"
        npz_path = artifacts_dir() / f"{safe_stem(post_id)}.npz"
        if raw_post_npz.exists() and raw_post_npz != npz_path:
            raw_post_npz.replace(npz_path)
        posterior = posterior.model_copy(update={"ensemble_id": post_id})
        local_str, s3_uri = save_npz_artifact(post_id, npz_path)
        tc_id = _CURRENT_TC_ID.get()
        prior_tcs = list(prior_meta.summary.get("source_tool_call_ids", []))
        if tc_id and tc_id not in prior_tcs:
            prior_tcs.append(tc_id)
        post_rec = EnsembleMetadataRecord(
            ensemble_id=posterior.ensemble_id,
            cme_id=posterior.cme_id,
            target=posterior.target,
            as_of=resolved_as_of,
            n_members=posterior.n,
            seed=req.seed,
            s3_uri=s3_uri,
            local_path=local_str,
            summary={
                "ensemble_summary": posterior.model_dump(mode="json"),
                "analysis": analysis.model_dump(mode="json"),
                "k_infl": k_infl,
                "priors_version": priors_ver,
                "source_tool_call_ids": prior_tcs,
            },
        )
        _repo().put_ensemble_metadata(post_rec)
        return (
            resolved_as_of,
            {
                "ensemble": posterior.model_dump(mode="json"),
                "prior_ref": posterior.prior_ref,
                "ess": outcome.ess_after,
                "ess_before": outcome.ess_before,
                "ess_collapsed": outcome.ess_collapsed,
            },
            {"config_version": ens_cfg.config_version},
        )

    @application.get("/ensembles/{ensemble_id}")
    def get_ensemble(ensemble_id: str) -> dict[str, Any]:
        rec = _repo().get_ensemble_metadata(ensemble_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Ensemble not found")
        return rec.model_dump()

    @application.get("/risk")
    @audited_tool("compute_risk")
    def get_risk(
        mission: str = Query(...),
        ensemble_ids: str = Query(default=""),
        start: str = Query(...),
        end: str = Query(...),
        as_of: str | None = Query(default=None),
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(as_of, x_replay_session)
        cutoff = _parse_utc_dt(resolved_as_of, "as_of")
        start_dt = _parse_utc_dt(start, "start")
        end_dt = _parse_utc_dt(end, "end")
        try:
            geom = _compute_mission_geometry(mission, start_dt, end_dt, step_min=60)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"Ephemeris unavailable: {exc}") from exc

        eids = [e.strip() for e in ensemble_ids.split(",") if e.strip()]
        ens_inputs, source_tc_ids = _load_ensemble_inputs(eids, cutoff)
        risk_cfg = RiskConfig.from_json(DEFAULT_RISK_CONFIG_PATH)
        risk_series, diags = compute_hourly_risk(geom, cutoff, ensembles=ens_inputs, config=risk_cfg)
        return (
            resolved_as_of,
            {
                "risk": risk_series.model_dump(mode="json"),
                "diagnostics": [d.__dict__ for d in diags],
                "source_tool_call_ids": source_tc_ids,
            },
            {"config_version": risk_cfg.config_version},
        )

    @application.post("/plans")
    @audited_tool("create_plan")
    def create_plan(
        req: CreatePlanRequest,
        x_replay_session: str | None = Header(default=None),
    ) -> dict[str, Any]:
        resolved_as_of, _ = _resolve_as_of_and_session(req.as_of or req.queue.as_of.isoformat(), x_replay_session)
        cutoff = _parse_utc_dt(resolved_as_of, "as_of")
        queue = req.queue.model_copy(update={"as_of": cutoff})

        all_times = [j.earliest_start for j in queue.jobs] + [j.deadline for j in queue.jobs]
        start_dt = min([cutoff, *all_times])
        end_dt = max([cutoff + timedelta(hours=24), *all_times])
        try:
            geom = _compute_mission_geometry(queue.mission_id, start_dt, end_dt, step_min=60)
        except FileNotFoundError as exc:
            raise HTTPException(status_code=503, detail=f"Ephemeris unavailable: {exc}") from exc

        ens_inputs, source_tc_ids = _load_ensemble_inputs(req.ensemble_ids, cutoff)
        if req.margin_h > 0:
            for ei in ens_inputs:
                if isinstance(ei.arrays, dict) and "arrival_hours" in ei.arrays:
                    ei.arrays["arrival_hours"] = ei.arrays["arrival_hours"] - req.margin_h
        base_risk_cfg = RiskConfig.from_json(DEFAULT_RISK_CONFIG_PATH)
        risk_cfg = RiskConfig(
            **{
                **base_risk_cfg.__dict__,
                "disturbance_duration_h": req.disturbance_duration_h + req.margin_h,
            }
        )
        risk_series, _ = compute_hourly_risk(geom, cutoff, ensembles=ens_inputs, config=risk_cfg)

        if req.frozen_plan_id:
            prev_rec = _repo().get_plan(req.frozen_plan_id)
            if prev_rec is None:
                raise HTTPException(status_code=404, detail=f"frozen_plan_id {req.frozen_plan_id!r} not found.")
            prev_plan = SchedulePlan.model_validate(prev_rec.plan_json["schedule_plan"])
            frozen = [a for a in prev_plan.assignments if a.window_start is not None and a.window_start < cutoff]
            frozen_ids = {a.job_id for a in frozen}
            rem_jobs = [j for j in queue.jobs if j.id not in frozen_ids]
            if not rem_jobs:
                sched_plan = prev_plan.model_copy(update={"as_of": cutoff})
            else:
                rem_queue = queue.model_copy(update={"jobs": rem_jobs})
                replanned = schedule_jobs(
                    rem_queue,
                    risk_series,
                    geom,
                    seed=req.seed,
                    bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
                    risk_aversion=req.risk_aversion,
                )
                sched_plan = replanned.model_copy(update={"assignments": frozen + replanned.assignments})
            for tid in prev_rec.plan_json.get("source_tool_call_ids", []):
                if tid not in source_tc_ids:
                    source_tc_ids.append(tid)
        else:
            sched_plan = schedule_jobs(
                queue,
                risk_series,
                geom,
                seed=req.seed,
                bandwidth_mb_per_h=risk_cfg.default_bandwidth_mb_per_h,
                risk_aversion=req.risk_aversion,
            )

        plan_hash_input = {
            "queue": queue.model_dump(mode="json"),
            "ensemble_ids": req.ensemble_ids,
            "risk_aversion": req.risk_aversion,
            "seed": req.seed,
            "frozen_plan_id": req.frozen_plan_id,
            "disturbance_duration_h": req.disturbance_duration_h,
            "margin_h": req.margin_h,
            "as_of": resolved_as_of,
        }
        pid = "plan_" + _hash_payload(plan_hash_input)[:16]
        sched_plan = sched_plan.model_copy(update={"plan_id": pid})

        tc_id = _CURRENT_TC_ID.get()
        if tc_id and tc_id not in source_tc_ids:
            source_tc_ids.append(tc_id)

        # Include matching get_risk tool_calls if any were run for these ensembles
        for tc in _repo().list_tool_calls():
            if tc.tool_name == "compute_risk" and tc.as_of == resolved_as_of and tc.tool_call_id not in source_tc_ids:
                source_tc_ids.append(tc.tool_call_id)

        existing = _repo().get_plan(pid)
        if existing is None:
            now = utc_now_iso()
            rec = PlanRecord(
                plan_id=pid,
                mission_id=queue.mission_id,
                as_of=resolved_as_of,
                status="proposed",
                plan_json={
                    "schedule_plan": sched_plan.model_dump(mode="json"),
                    "source_tool_call_ids": source_tc_ids,
                    "ensemble_ids": req.ensemble_ids,
                    "frozen_plan_id": req.frozen_plan_id,
                },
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
        else:
            rec = existing

        high_risk_jobs = [
            a.job_id for a in sched_plan.assignments if "high_risk_fallback" in a.constraints_applied
        ]
        return (
            resolved_as_of,
            {
                "plan": rec.model_dump(),
                "schedule_plan": sched_plan.model_dump(mode="json"),
                "high_risk_fallback_jobs": high_risk_jobs,
                "source_tool_call_ids": source_tc_ids,
            },
            {"plan_id": pid, "config_version": risk_cfg.config_version},
        )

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

    @application.get("/plans/{plan_id}/diff")
    @audited_tool("diff_plans", plan_id_fn=lambda kw: kw.get("plan_id"))
    def diff_plans(plan_id: str, against: str = Query(...)) -> dict[str, Any]:
        rec_a = _repo().get_plan(plan_id)
        rec_b = _repo().get_plan(against)
        if rec_a is None:
            raise HTTPException(status_code=404, detail=f"Plan {plan_id!r} not found.")
        if rec_b is None:
            raise HTTPException(status_code=404, detail=f"Plan {against!r} not found.")
        sp_a = rec_a.plan_json.get("schedule_plan", {})
        sp_b = rec_b.plan_json.get("schedule_plan", {})
        diff = plan_diff_summary(sp_a, sp_b)
        return rec_a.as_of, {"plan_id": plan_id, "against": against, **diff}, {"plan_id": plan_id}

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
        accepted_risks = plan.plan_json.get("accepted_risks") or []
        if decision == "approved" and accepted_risks:
            required_ids = {str(r["id"]) for r in accepted_risks}
            provided_ids = {str(x) for x in req.acknowledged_risk_ids}
            missing = sorted(required_ids - provided_ids)
            if missing:
                raise HTTPException(
                    status_code=422,
                    detail=f"Must acknowledge all accepted_risks before approval; missing={missing}",
                )
        now = utc_now_iso()
        appr = ApprovalRecord(
            approval_id=_new_id("appr"),
            plan_id=plan_id,
            decision=decision,
            approver=req.approver,
            comment=req.comment,
            acknowledged_risk_ids=list(req.acknowledged_risk_ids),
            created_at=now,
        )
        _repo().put_approval(appr)
        if decision == "approved" and not any(a.decision == "approved" for a in _repo().list_approvals(plan_id)):
            raise HTTPException(status_code=500, detail="Approval gating invariant violated.")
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
        return (
            plan.as_of,
            {"approval": appr.model_dump(), "status": decision, "acknowledged_risk_ids": appr.acknowledged_risk_ids},
            {"plan_id": plan_id},
        )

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
        sess_id = req.replay_session or x_replay_session
        resolved_as_of, session = _resolve_as_of_and_session(req.as_of, sess_id)
        run_id = _new_id("run")
        rec = make_run_record(run_id, req.mission_id, resolved_as_of)
        _repo().put_run(rec)
        payload = req.model_dump()
        if session is not None:
            payload["obs_mode"] = session.metadata.get("obs_mode", "published")
            payload["obs_latency_h"] = session.metadata.get("obs_latency_h", 2.0)
        _worker().submit(run_id, req.mission_id, resolved_as_of, payload, _repo())
        return resolved_as_of, {"run_id": run_id, "status": "queued"}, {}

    @application.get("/runs/{run_id}")
    def get_run(run_id: str) -> dict[str, Any]:
        rec = _repo().get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")
        d = rec.model_dump()
        res = rec.result or {}
        d["plan_id"] = res.get("plan_id")
        d["rendered_brief"] = res.get("rendered_brief")
        return d

    @application.get("/runs/{run_id}/events")
    def get_run_events(run_id: str, after_seq: int = Query(default=0, ge=0)) -> dict[str, Any]:
        rec = _repo().get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")
        events = _repo().list_run_events(run_id, after_seq=after_seq)
        return {"run_id": run_id, "events": [e.model_dump() for e in events], "count": len(events)}

    @application.get("/runs/{run_id}/stream")
    def stream_run_events(run_id: str, after_seq: int = Query(default=0, ge=0)) -> StreamingResponse:
        rec = _repo().get_run(run_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Run not found")

        def _gen():
            for ev in _repo().list_run_events(run_id, after_seq=after_seq):
                yield f"id: {ev.seq}\nevent: run_event\ndata: {json.dumps(ev.model_dump())}\n\n"
            cur = _repo().get_run(run_id)
            yield f"event: status\ndata: {json.dumps({'run_id': run_id, 'status': cur.status if cur else 'unknown'})}\n\n"

        return StreamingResponse(_gen(), media_type="text/event-stream")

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

    @application.post("/replay/{session_id}/seek")
    @audited_tool("seek_replay")
    def seek_replay(session_id: str, req: SeekReplayRequest) -> dict[str, Any]:
        rec = _repo().get_replay_session(session_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Replay session not found")
        next_iso = parse_utc_as_of(req.clock)
        updated = rec.model_copy(update={"as_of": next_iso})
        _repo().put_replay_session(updated)
        return next_iso, {"session_id": session_id, "as_of": next_iso, "replay_session": updated.model_dump()}, {}

    @application.get("/results")
    def get_results() -> dict[str, Any]:
        results_dir = Path("docs/results")
        entries: list[dict[str, Any]] = []
        has_final_2024 = False
        if results_dir.exists():
            for p in sorted(results_dir.iterdir()):
                if p.suffix.lower() not in (".json", ".md") or not p.is_file():
                    continue
                if "2024" in p.name:
                    has_final_2024 = True
                raw = p.read_text(encoding="utf-8")
                parsed: Any = json.loads(raw) if p.suffix.lower() == ".json" else raw
                entries.append({"filename": p.name, "format": p.suffix.lstrip(".").lower(), "content": parsed})
        return {
            "has_final_2024": has_final_2024,
            "message": (
                "Final 2024 test-split results present."
                if has_final_2024
                else "No final 2024 test-split result file exists in docs/results/; validation 2022-2023 only."
            ),
            "files": entries,
            "limitations": [
                "Synthetic jobs: arrival-straddling schedules (core/benchmarks/jobs_generator.py), not real spacecraft telemetry.",
                "Model-based truth: ground truth is a 24 h post-IPS degradation mask plus geometry occlusion/moratoria.",
                "Shared duration assumption: planner and truth share the 24 h disturbance-duration assumption.",
                "In-sample calibration: priors and heuristics are calibrated on 2022-2023 TRAIN data.",
                "Validation years only: no 2024 test-split result is reported unless a final 2024 file is committed in docs/results/.",
            ],
        }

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

    return application


app = create_app()

# Cache for Mangum adapter to avoid re-instantiation on every request in AWS Lambda.
_mangum_handler: Any = None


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

    # Lazy-load and cache Mangum adapter to optimize performance and cold starts.
    global _mangum_handler
    if _mangum_handler is None:
        from mangum import Mangum  # pragma: no cover

        _mangum_handler = Mangum(app, lifespan="off")  # pragma: no cover

    return _mangum_handler(event, context)
