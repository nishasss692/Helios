"""SQLite implementation of HeliosRepository (thread-safe for local async worker). OWNER: Person B."""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any

from .repository import (
    ApprovalRecord,
    AuditImmutableError,
    ConfigVersionRecord,
    EnsembleMetadataRecord,
    PlanRecord,
    PlanStatusEventRecord,
    ReplaySessionRecord,
    RunEventRecord,
    RunRecord,
    ToolCallRecord,
)


class SQLiteRepository:
    def __init__(self, db_path: str | Path = ":memory:") -> None:
        self._db_path = str(db_path)
        if self._db_path != ":memory:":
            Path(self._db_path).parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._conn = sqlite3.connect(self._db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._init_schema()

    def _init_schema(self) -> None:
        with self._lock:
            self._conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS tool_call (
                    tool_call_id TEXT PRIMARY KEY,
                    plan_id TEXT,
                    tool_name TEXT NOT NULL,
                    as_of TEXT NOT NULL,
                    inputs_json TEXT NOT NULL,
                    outputs_json TEXT NOT NULL,
                    output_hash TEXT NOT NULL DEFAULT '',
                    status TEXT NOT NULL DEFAULT 'ok',
                    duration_ms REAL NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_tool_call_plan_id ON tool_call (plan_id, created_at);

                CREATE TABLE IF NOT EXISTS plan (
                    plan_id TEXT PRIMARY KEY,
                    mission_id TEXT NOT NULL,
                    as_of TEXT NOT NULL,
                    status TEXT NOT NULL,
                    plan_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS plan_status_event (
                    event_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    actor TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (plan_id, event_id)
                );

                CREATE TABLE IF NOT EXISTS approval (
                    approval_id TEXT NOT NULL,
                    plan_id TEXT NOT NULL,
                    decision TEXT NOT NULL,
                    approver TEXT NOT NULL,
                    comment TEXT NOT NULL,
                    acknowledged_risk_ids_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (plan_id, approval_id)
                );

                CREATE TABLE IF NOT EXISTS replay_session (
                    session_id TEXT PRIMARY KEY,
                    cme_id TEXT NOT NULL,
                    as_of TEXT NOT NULL,
                    status TEXT NOT NULL,
                    metadata_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS config_version (
                    config_name TEXT NOT NULL,
                    version TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (config_name, version)
                );

                CREATE TABLE IF NOT EXISTS run (
                    run_id TEXT PRIMARY KEY,
                    mission_id TEXT NOT NULL,
                    as_of TEXT NOT NULL,
                    status TEXT NOT NULL,
                    progress REAL NOT NULL,
                    result_json TEXT,
                    error TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS run_event (
                    run_id TEXT NOT NULL,
                    seq INTEGER NOT NULL,
                    agent TEXT NOT NULL,
                    state TEXT NOT NULL,
                    input_hash TEXT NOT NULL,
                    output_json TEXT NOT NULL,
                    tool_call_ids_json TEXT NOT NULL,
                    duration_ms REAL NOT NULL,
                    created_at TEXT NOT NULL,
                    PRIMARY KEY (run_id, seq)
                );

                CREATE TABLE IF NOT EXISTS ensemble_metadata (
                    ensemble_id TEXT PRIMARY KEY,
                    cme_id TEXT NOT NULL,
                    target TEXT NOT NULL,
                    as_of TEXT NOT NULL,
                    n_members INTEGER NOT NULL,
                    seed INTEGER NOT NULL,
                    s3_uri TEXT,
                    local_path TEXT,
                    summary_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                """
            )
            self._conn.commit()

    # Audit: tool_call (write-once)
    def put_tool_call(self, record: ToolCallRecord) -> None:
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO tool_call
                    (tool_call_id, plan_id, tool_name, as_of, inputs_json, outputs_json, output_hash, status, duration_ms, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.tool_call_id,
                        record.plan_id,
                        record.tool_name,
                        record.as_of,
                        json.dumps(record.inputs),
                        json.dumps(record.outputs),
                        record.output_hash,
                        record.status,
                        record.duration_ms,
                        record.created_at,
                    ),
                )
                self._conn.commit()
            except sqlite3.IntegrityError as exc:
                raise AuditImmutableError(f"tool_call {record.tool_call_id} already exists.") from exc

    def get_tool_call(self, tool_call_id: str) -> ToolCallRecord | None:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM tool_call WHERE tool_call_id = ?", (tool_call_id,)
            ).fetchone()
        if r is None:
            return None
        return ToolCallRecord(
            tool_call_id=r["tool_call_id"],
            plan_id=r["plan_id"],
            tool_name=r["tool_name"],
            as_of=r["as_of"],
            inputs=json.loads(r["inputs_json"]),
            outputs=json.loads(r["outputs_json"]),
            output_hash=r["output_hash"],
            status=r["status"],
            duration_ms=float(r["duration_ms"]),
            created_at=r["created_at"],
        )

    def list_tool_calls(self, plan_id: str | None = None) -> list[ToolCallRecord]:
        with self._lock:
            if plan_id is not None:
                rows = self._conn.execute(
                    "SELECT * FROM tool_call WHERE plan_id = ? ORDER BY created_at ASC", (plan_id,)
                ).fetchall()
            else:
                rows = self._conn.execute("SELECT * FROM tool_call ORDER BY created_at ASC").fetchall()
        return [
            ToolCallRecord(
                tool_call_id=r["tool_call_id"],
                plan_id=r["plan_id"],
                tool_name=r["tool_name"],
                as_of=r["as_of"],
                inputs=json.loads(r["inputs_json"]),
                outputs=json.loads(r["outputs_json"]),
                output_hash=r["output_hash"],
                status=r["status"],
                duration_ms=float(r["duration_ms"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # plan
    def put_plan(self, record: PlanRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO plan (plan_id, mission_id, as_of, status, plan_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.plan_id,
                    record.mission_id,
                    record.as_of,
                    record.status,
                    json.dumps(record.plan_json),
                    record.created_at,
                    record.updated_at,
                ),
            )
            self._conn.commit()

    def get_plan(self, plan_id: str) -> PlanRecord | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM plan WHERE plan_id = ?", (plan_id,)).fetchone()
        if r is None:
            return None
        return PlanRecord(
            plan_id=r["plan_id"],
            mission_id=r["mission_id"],
            as_of=r["as_of"],
            status=r["status"],
            plan_json=json.loads(r["plan_json"]),
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def update_plan_status(self, plan_id: str, status: str, updated_at: str) -> None:
        with self._lock:
            self._conn.execute(
                "UPDATE plan SET status = ?, updated_at = ? WHERE plan_id = ?",
                (status, updated_at, plan_id),
            )
            self._conn.commit()

    # Audit: plan_status_event (write-once)
    def put_plan_status_event(self, record: PlanStatusEventRecord) -> None:
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO plan_status_event (event_id, plan_id, status, actor, reason, created_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (record.event_id, record.plan_id, record.status, record.actor, record.reason, record.created_at),
                )
                self._conn.commit()
            except sqlite3.IntegrityError as exc:
                raise AuditImmutableError(f"plan_status_event {record.event_id} already exists.") from exc

    def list_plan_status_events(self, plan_id: str) -> list[PlanStatusEventRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM plan_status_event WHERE plan_id = ? ORDER BY created_at ASC", (plan_id,)
            ).fetchall()
        return [
            PlanStatusEventRecord(
                event_id=r["event_id"],
                plan_id=r["plan_id"],
                status=r["status"],
                actor=r["actor"],
                reason=r["reason"],
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # Audit: approval (write-once)
    def put_approval(self, record: ApprovalRecord) -> None:
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO approval (approval_id, plan_id, decision, approver, comment, acknowledged_risk_ids_json, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.approval_id,
                        record.plan_id,
                        record.decision,
                        record.approver,
                        record.comment,
                        json.dumps(record.acknowledged_risk_ids),
                        record.created_at,
                    ),
                )
                self._conn.commit()
            except sqlite3.IntegrityError as exc:
                raise AuditImmutableError(f"approval {record.approval_id} already exists.") from exc

    def list_approvals(self, plan_id: str) -> list[ApprovalRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM approval WHERE plan_id = ? ORDER BY created_at ASC", (plan_id,)
            ).fetchall()
        return [
            ApprovalRecord(
                approval_id=r["approval_id"],
                plan_id=r["plan_id"],
                decision=r["decision"],
                approver=r["approver"],
                comment=r["comment"],
                acknowledged_risk_ids=json.loads(r["acknowledged_risk_ids_json"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # replay_session
    def put_replay_session(self, record: ReplaySessionRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO replay_session (session_id, cme_id, as_of, status, metadata_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    record.session_id,
                    record.cme_id,
                    record.as_of,
                    record.status,
                    json.dumps(record.metadata),
                    record.created_at,
                ),
            )
            self._conn.commit()

    def get_replay_session(self, session_id: str) -> ReplaySessionRecord | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM replay_session WHERE session_id = ?", (session_id,)).fetchone()
        if r is None:
            return None
        return ReplaySessionRecord(
            session_id=r["session_id"],
            cme_id=r["cme_id"],
            as_of=r["as_of"],
            status=r["status"],
            metadata=json.loads(r["metadata_json"]),
            created_at=r["created_at"],
        )

    # config_version
    def put_config_version(self, record: ConfigVersionRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO config_version (config_name, version, payload_json, created_at)
                VALUES (?, ?, ?, ?)
                """,
                (record.config_name, record.version, json.dumps(record.payload), record.created_at),
            )
            self._conn.commit()

    def get_config_version(self, config_name: str, version: str | None = None) -> ConfigVersionRecord | None:
        with self._lock:
            if version is not None:
                r = self._conn.execute(
                    "SELECT * FROM config_version WHERE config_name = ? AND version = ?",
                    (config_name, version),
                ).fetchone()
            else:
                r = self._conn.execute(
                    "SELECT * FROM config_version WHERE config_name = ? ORDER BY created_at DESC LIMIT 1",
                    (config_name,),
                ).fetchone()
        if r is None:
            return None
        return ConfigVersionRecord(
            config_name=r["config_name"],
            version=r["version"],
            payload=json.loads(r["payload_json"]),
            created_at=r["created_at"],
        )

    # run
    def put_run(self, record: RunRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO run
                (run_id, mission_id, as_of, status, progress, result_json, error, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.run_id,
                    record.mission_id,
                    record.as_of,
                    record.status,
                    record.progress,
                    json.dumps(record.result) if record.result is not None else None,
                    record.error,
                    record.created_at,
                    record.updated_at,
                ),
            )
            self._conn.commit()

    def get_run(self, run_id: str) -> RunRecord | None:
        with self._lock:
            r = self._conn.execute("SELECT * FROM run WHERE run_id = ?", (run_id,)).fetchone()
        if r is None:
            return None
        return RunRecord(
            run_id=r["run_id"],
            mission_id=r["mission_id"],
            as_of=r["as_of"],
            status=r["status"],
            progress=float(r["progress"]),
            result=json.loads(r["result_json"]) if r["result_json"] is not None else None,
            error=r["error"],
            created_at=r["created_at"],
            updated_at=r["updated_at"],
        )

    def update_run(
        self,
        run_id: str,
        status: str,
        progress: float,
        updated_at: str,
        result: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute(
                """
                UPDATE run
                SET status = ?, progress = ?, result_json = ?, error = ?, updated_at = ?
                WHERE run_id = ?
                """,
                (
                    status,
                    progress,
                    json.dumps(result) if result is not None else None,
                    error,
                    updated_at,
                    run_id,
                ),
            )
            self._conn.commit()

    # Audit: run_event (write-once)
    def put_run_event(self, record: RunEventRecord) -> None:
        with self._lock:
            try:
                self._conn.execute(
                    """
                    INSERT INTO run_event
                    (run_id, seq, agent, state, input_hash, output_json, tool_call_ids_json, duration_ms, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record.run_id,
                        record.seq,
                        record.agent,
                        record.state,
                        record.input_hash,
                        json.dumps(record.output),
                        json.dumps(record.tool_call_ids),
                        record.duration_ms,
                        record.created_at,
                    ),
                )
                self._conn.commit()
            except sqlite3.IntegrityError as exc:
                raise AuditImmutableError(f"run_event ({record.run_id}, {record.seq}) already exists.") from exc

    def list_run_events(self, run_id: str, after_seq: int = 0) -> list[RunEventRecord]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM run_event WHERE run_id = ? AND seq > ? ORDER BY seq ASC",
                (run_id, after_seq),
            ).fetchall()
        return [
            RunEventRecord(
                run_id=r["run_id"],
                seq=int(r["seq"]),
                agent=r["agent"],
                state=r["state"],
                input_hash=r["input_hash"],
                output=json.loads(r["output_json"]),
                tool_call_ids=json.loads(r["tool_call_ids_json"]),
                duration_ms=float(r["duration_ms"]),
                created_at=r["created_at"],
            )
            for r in rows
        ]

    # ensemble_metadata
    def put_ensemble_metadata(self, record: EnsembleMetadataRecord) -> None:
        with self._lock:
            self._conn.execute(
                """
                INSERT OR REPLACE INTO ensemble_metadata
                (ensemble_id, cme_id, target, as_of, n_members, seed, s3_uri, local_path, summary_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    record.ensemble_id,
                    record.cme_id,
                    record.target,
                    record.as_of,
                    record.n_members,
                    record.seed,
                    record.s3_uri,
                    record.local_path,
                    json.dumps(record.summary),
                    record.created_at,
                ),
            )
            self._conn.commit()

    def get_ensemble_metadata(self, ensemble_id: str) -> EnsembleMetadataRecord | None:
        with self._lock:
            r = self._conn.execute(
                "SELECT * FROM ensemble_metadata WHERE ensemble_id = ?", (ensemble_id,)
            ).fetchone()
        if r is None:
            return None
        return EnsembleMetadataRecord(
            ensemble_id=r["ensemble_id"],
            cme_id=r["cme_id"],
            target=r["target"],
            as_of=r["as_of"],
            n_members=int(r["n_members"]),
            seed=int(r["seed"]),
            s3_uri=r["s3_uri"],
            local_path=r["local_path"],
            summary=json.loads(r["summary_json"]),
            created_at=r["created_at"],
        )
