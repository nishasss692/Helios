"""Asynchronous run worker interface (ThreadRunWorker local, LambdaAsyncRunWorker on AWS). OWNER: Person B."""
from __future__ import annotations

import json
import os
import threading
from collections.abc import Callable
from typing import Any, Protocol

from server.db import HeliosRepository, RunRecord, utc_now_iso


class RunWorker(Protocol):
    """Interface for executing asynchronous agent/pipeline runs."""

    def submit(
        self,
        run_id: str,
        mission_id: str,
        as_of: str,
        payload: dict[str, Any],
        repo: HeliosRepository,
    ) -> None: ...


def execute_run(
    run_id: str,
    mission_id: str,
    as_of: str,
    payload: dict[str, Any],
    repo: HeliosRepository,
    runner: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None,
) -> None:
    """Run the work and write progress/result to the run table."""
    if runner is None and (
        payload.get("job_queue") is not None
        or payload.get("replay_session") is not None
        or payload.get("trigger") not in (None, "auto")
    ):
        from server.agents.crew import run_agent_crew
        from server.agents.llm import get_llm_client
        from server.api.main import create_app
        from server.api.tool_registry import ServiceToolRegistry

        app = create_app(repo=repo)
        registry = ServiceToolRegistry(app, repo)
        llm = get_llm_client()
        trigger = str(payload.get("cme_id") or payload.get("trigger") or "auto")
        job_queue = payload.get("job_queue") or {
            "mission_id": mission_id,
            "as_of": as_of,
            "jobs": [],
        }
        try:
            run_agent_crew(
                run_id=run_id,
                mission_id=mission_id,
                as_of=as_of,
                trigger=trigger,
                job_queue=job_queue,
                registry=registry,
                llm=llm,
                repo=repo,
                obs_mode=str(payload.get("obs_mode", "published")),
                obs_latency_h=float(payload.get("obs_latency_h", 2.0)),
                frozen_plan_id=payload.get("frozen_plan_id"),
            )
        except Exception as exc:  # pragma: no cover
            repo.update_run(
                run_id,
                status="failed",
                progress=1.0,
                updated_at=utc_now_iso(),
                error=str(exc),
            )
        return

    fn = runner or _default_run_fn
    try:
        repo.update_run(run_id, status="running", progress=0.5, updated_at=utc_now_iso())
        result = fn(mission_id, as_of, payload)
        repo.update_run(
            run_id,
            status="completed",
            progress=1.0,
            updated_at=utc_now_iso(),
            result=result,
        )
    except Exception as exc:  # pragma: no cover - defensive error capture
        repo.update_run(
            run_id,
            status="failed",
            progress=1.0,
            updated_at=utc_now_iso(),
            error=str(exc),
        )


class ThreadRunWorker:
    """Local background-thread worker that executes a run and writes progress to the run table."""

    def __init__(self, runner: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None) -> None:
        self._runner = runner

    def submit(
        self,
        run_id: str,
        mission_id: str,
        as_of: str,
        payload: dict[str, Any],
        repo: HeliosRepository,
    ) -> None:
        t = threading.Thread(
            target=execute_run,
            args=(run_id, mission_id, as_of, payload, repo, self._runner),
            name=f"helios-run-{run_id}",
            daemon=True,
        )
        t.start()


class LambdaAsyncRunWorker:
    """AWS Lambda worker invoking the same function asynchronously (InvocationType='Event')."""

    def __init__(
        self,
        function_name: str | None = None,
        lambda_client: Any = None,
    ) -> None:
        self._function_name = function_name
        self._client = lambda_client

    def _get_client(self) -> Any:
        if self._client is None:
            import boto3

            self._client = boto3.client("lambda")
        return self._client

    def submit(
        self,
        run_id: str,
        mission_id: str,
        as_of: str,
        payload: dict[str, Any],
        repo: HeliosRepository,
    ) -> None:
        del repo  # Target Lambda invocation updates the run table asynchronously
        fn_name = self._function_name or os.environ.get(
            "HELIOS_LAMBDA_FUNCTION_NAME",
            os.environ.get("AWS_LAMBDA_FUNCTION_NAME", "helios-api"),
        )
        body = {
            "helios_run_id": run_id,
            "mission_id": mission_id,
            "as_of": as_of,
            "payload": payload,
        }
        self._get_client().invoke(
            FunctionName=fn_name,
            InvocationType="Event",
            Payload=json.dumps(body).encode("utf-8"),
        )


def get_run_worker(worker_mode: str | None = None) -> RunWorker:
    """Select RunWorker via HELIOS_RUN_WORKER=thread|lambda (default 'thread')."""
    mode = (worker_mode or os.environ.get("HELIOS_RUN_WORKER", "thread")).strip().lower()
    if mode == "thread":
        return ThreadRunWorker()
    if mode == "lambda":
        return LambdaAsyncRunWorker()
    raise ValueError(f"Unsupported HELIOS_RUN_WORKER={mode!r}; expected 'thread' or 'lambda'.")


def _default_run_fn(mission_id: str, as_of: str, payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "mission_id": mission_id,
        "as_of": as_of,
        "summary": "Async run completed.",
        "cme_id": payload.get("cme_id"),
    }


def make_run_record(run_id: str, mission_id: str, as_of: str) -> RunRecord:
    now = utc_now_iso()
    return RunRecord(
        run_id=run_id,
        mission_id=mission_id,
        as_of=as_of,
        status="queued",
        progress=0.0,
        created_at=now,
        updated_at=now,
    )
