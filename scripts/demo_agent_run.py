"""Offline agent crew replay demo for 2023-11-22T21:36:00-CME-001 (SYNTHETIC queue). OWNER: Person B."""
from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from server.agents.crew import run_agent_crew
from server.agents.llm import RecordedLLM, RuleLLM
from server.api.main import create_app
from server.api.tool_registry import ServiceToolRegistry
from server.api.worker import make_run_record
from server.db import get_repository

CME_ID = "2023-11-22T21:36:00-CME-001"
EARTH_SHOCK = datetime(2023, 11, 25, 7, 59, tzinfo=timezone.utc)
EARTH_SHOCK_END = EARTH_SHOCK + timedelta(hours=24)


def _overlaps_shock(ws: str | None, we: str | None) -> bool:
    if not ws or not we:
        return False
    s = datetime.fromisoformat(ws.replace("Z", "+00:00"))
    e = datetime.fromisoformat(we.replace("Z", "+00:00"))
    return max(s, EARTH_SHOCK) < min(e, EARTH_SHOCK_END)


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    os.environ["HELIOS_DB_BACKEND"] = "sqlite"
    os.environ["HELIOS_SQLITE_PATH"] = str(tmp / "agent_demo.sqlite")
    os.environ["HELIOS_SNAPSHOT_DIR"] = "data/snapshots/day1"
    os.environ["HELIOS_SNAPSHOT_FILENAME"] = "day1_fixture.json"
    os.environ["HELIOS_ARTIFACTS_DIR"] = str(tmp / "artifacts")

    repo = get_repository()
    app = create_app(repo=repo)
    client = TestClient(app)
    registry = ServiceToolRegistry(app, repo)
    llm = RecordedLLM(fallback=RuleLLM())

    # SYNTHETIC job queue (labelled synthetic)
    synthetic_queue = {
        "mission_id": "earth-demo",
        "as_of": "2023-11-23T19:00:00Z",
        "jobs": [
            {
                "id": "SYNTH-CMD-1",
                "type": "critical_command",
                "size_mb": 50.0,
                "value": 100.0,
                "earliest_start": "2023-11-24T06:00:00Z",
                "deadline": "2023-11-24T12:00:00Z",
                "max_loss_prob": 0.05,
            },
            {
                "id": "SYNTH-SCI-1",
                "type": "science_downlink",
                "size_mb": 100.0,
                "value": 80.0,
                "earliest_start": "2023-11-25T07:00:00Z",
                "deadline": "2023-11-26T20:00:00Z",
                "max_loss_prob": 0.15,
            },
        ],
    }

    # Replay session at 2023-11-23T19:00Z
    sess = client.post(
        "/replay",
        json={"cme_id": CME_ID, "start_clock": "2023-11-23T19:00:00Z", "obs_mode": "latency", "obs_latency_h": 2.0},
    ).json()["result"]
    sid = sess["session_id"]

    # Run 1 (prior)
    run1_id = "run_demo_1"
    repo.put_run(make_run_record(run1_id, "earth-demo", "2023-11-23T19:00:00+00:00"))
    res1 = run_agent_crew(
        run1_id, "earth-demo", "2023-11-23T19:00:00+00:00", CME_ID, synthetic_queue, registry, llm, repo,
        obs_mode="latency", obs_latency_h=2.0,
    )

    # Step clock to 2023-11-25T06:30Z (+35.5h) and Run 2 (with STEREO-A observation + frozen Plan 1)
    step = client.post(f"/replay/{sid}/step", json={"hours": 35.5}).json()["result"]
    run2_id = "run_demo_2"
    repo.put_run(make_run_record(run2_id, "earth-demo", step["as_of"]))
    res2 = run_agent_crew(
        run2_id, "earth-demo", step["as_of"], CME_ID, {**synthetic_queue, "as_of": step["as_of"]}, registry, llm, repo,
        obs_mode="latency", obs_latency_h=2.0, frozen_plan_id=res1["plan_id"],
    )

    print("=== HELIOS AGENT CREW DEMO (SYNTHETIC JOB QUEUE) ===")
    print(f"Observed Earth shock: [{EARTH_SHOCK.isoformat()}, {EARTH_SHOCK_END.isoformat()})")

    for label, rid, res in [("RUN 1 (2023-11-23T19:00Z)", run1_id, res1), ("RUN 2 (2023-11-25T06:30Z, STEREO-A latency)", run2_id, res2)]:
        print(f"\n--- {label} | status={res['status']} | plan_id={res.get('plan_id')} ---")
        print("Event trace:")
        for ev in repo.list_run_events(rid):
            print(f"  seq={ev.seq:2d} | {ev.agent:13s} | {ev.state:18s} | tcs={ev.tool_call_ids}")
        print("RedTeam table:")
        for row in (res.get("redteam") or {}).get("matrix", []):
            if row.get("role") == "resilience":
                extra = f" | alt_window={row.get('alternative_feasible_window')}"
            else:
                extra = f" | failed={row.get('failed_jobs')} | feasibility={row.get('feasibility')}"
            print(
                f"  {row['scenario']:30s} [{row.get('role', 'storm_gate'):10s}] | "
                f"loss_frac={row.get('job_loss_fractions')}{extra}"
            )
        if res.get("accepted_risks"):
            print(f"Accepted risks (unavoidable): {res['accepted_risks']}")
        if res["status"] == "needs_human":
            print(f"Status=needs_human: {res.get('why_no_revision_helped')}")
        print(f"Verifier: passed={(res.get('verifier') or {}).get('passed')} violations={(res.get('verifier') or {}).get('violations')}")
        print(f"Rendered Brief:\n{res.get('rendered_brief')}")
        if res.get("plan_id"):
            sp = repo.get_plan(res["plan_id"]).plan_json["schedule_plan"]
            print("Plan windows:")
            for a in sp["assignments"]:
                ov = _overlaps_shock(a["window_start"], a["window_end"])
                print(f"  {a['job_id']:12s} | {a['action']:12s} | {a['window_start']} .. {a['window_end']} | shock_overlap={ov}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
