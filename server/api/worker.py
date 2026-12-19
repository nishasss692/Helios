"""Asynchronous run worker interface (ThreadRunWorker for local mode). OWNER: Person B."""
from __future__ import annotations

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


class ThreadRunWorker:
    """Local background-thread worker that executes a run and writes progress to the run table."""

    def __init__(self, runner: Callable[[str, str, dict[str, Any]], dict[str, Any]] | None = None) -> None:
        self._runner = runner or _default_run_fn

    def submit(
        self,
        run_id: str,
        mission_id: str,
        as_of: str,
        payload: dict[str, Any],
        repo: HeliosRepository,
    ) -> None:
        def _work() -> None:
            try:
                repo.update_run(run_id, status="running", progress=0.5, updated_at=utc_now_iso())
                result = self._runner(mission_id, as_of, payload)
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

        t = threading.Thread(target=_work, name=f"helios-run-{run_id}", daemon=True)
        t.start()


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
