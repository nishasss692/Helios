"""Offline API replay demo for 2023-11-22T21:36:00-CME-001 (SYNTHETIC job queue). OWNER: Person B."""
from __future__ import annotations

import os
import tempfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from server.api.main import create_app
from server.db import get_repository

CME_ID = "2023-11-22T21:36:00-CME-001"
STA_IPS_ID = "2023-11-25T04:30:00-IPS-001"
EARTH_SHOCK = datetime(2023, 11, 25, 7, 59, tzinfo=timezone.utc)
EARTH_SHOCK_END = EARTH_SHOCK + timedelta(hours=24)


def _overlaps_shock(w_start: str | None, w_end: str | None) -> bool:
    if not w_start or not w_end:
        return False
    s = datetime.fromisoformat(w_start.replace("Z", "+00:00"))
    e = datetime.fromisoformat(w_end.replace("Z", "+00:00"))
    return max(s, EARTH_SHOCK) < min(e, EARTH_SHOCK_END)


def main() -> int:
    tmp = Path(tempfile.mkdtemp())
    os.environ["HELIOS_DB_BACKEND"] = "sqlite"
    os.environ["HELIOS_SQLITE_PATH"] = str(tmp / "demo.sqlite")
    os.environ["HELIOS_SNAPSHOT_DIR"] = "data/snapshots/day1"
    os.environ["HELIOS_SNAPSHOT_FILENAME"] = "day1_fixture.json"
    os.environ["HELIOS_ARTIFACTS_DIR"] = str(tmp / "artifacts")

    repo = get_repository()
    client = TestClient(create_app(repo=repo))

    # 1. Create replay session at 2023-11-23T19:00Z (latency=2h)
    sess = client.post(
        "/replay",
        json={
            "cme_id": CME_ID,
            "start_clock": "2023-11-23T19:00:00Z",
            "obs_mode": "latency",
            "obs_latency_h": 2.0,
        },
    ).json()["result"]
    sid = sess["session_id"]
    headers = {"X-Replay-Session": sid}

    # 2. Prior ensemble + synthetic job queue (SYNTHETIC) + Plan 1
    ens1 = client.post(
        "/ensembles",
        json={"cme_id": CME_ID, "target": "earth", "n": 1000, "seed": 0},
        headers=headers,
    ).json()["result"]["ensemble"]
    eid1 = ens1["ensemble_id"]

    # SYNTHETIC job queue straddling the arrival window (labelled synthetic)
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
                "deadline": "2023-11-24T18:00:00Z",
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
    p1 = client.post(
        "/plans",
        json={"queue": synthetic_queue, "ensemble_ids": [eid1], "risk_aversion": 0.25, "seed": 0},
        headers=headers,
    ).json()["result"]
    p1_id = p1["plan"]["plan_id"]

    # 3. Step clock to 2023-11-25T06:30Z (+35.5h) and assimilate STEREO A in latency mode (2h)
    step_res = client.post(f"/replay/{sid}/step", json={"hours": 35.5}).json()["result"]
    post = client.post(
        f"/ensembles/{eid1}/assimilate",
        json={"observation_ips_id": STA_IPS_ID, "obs_mode": "latency", "obs_latency_h": 2.0, "seed": 0},
        headers=headers,
    ).json()["result"]
    eid2 = post["ensemble"]["ensemble_id"]

    # 4. Replan with already-executed jobs frozen
    p2 = client.post(
        "/plans",
        json={
            "queue": {**synthetic_queue, "as_of": step_res["as_of"]},
            "ensemble_ids": [eid2],
            "frozen_plan_id": p1_id,
            "risk_aversion": 0.25,
            "seed": 0,
        },
        headers=headers,
    ).json()["result"]
    p2_id = p2["plan"]["plan_id"]

    diff = client.get(f"/plans/{p2_id}/diff", params={"against": p1_id}).json()["result"]

    print("=== HELIOS API REPLAY DEMO (SYNTHETIC JOB QUEUE) ===")
    print(f"CME: {CME_ID}")
    print(f"Observed Earth shock: [{EARTH_SHOCK.isoformat()}, {EARTH_SHOCK_END.isoformat()})")
    print(f"Prior ensemble: {eid1} (hit_prob={ens1['hit_prob']:.3f})")
    print(f"Post  ensemble: {eid2} (ess_before={post['ess_before']:.1f}, ess={post['ess']:.1f}, collapsed={post['ess_collapsed']})")

    for label, sp in [("Plan 1 (prior @ 2023-11-23T19:00Z)", p1["schedule_plan"]), ("Plan 2 (post-assim @ 2023-11-25T06:30Z)", p2["schedule_plan"])]:
        print(f"\n{label}:")
        for a in sp["assignments"]:
            ov = _overlaps_shock(a["window_start"], a["window_end"])
            print(
                f"  {a['job_id']:12s} | {a['action']:14s} | {a['window_start']} .. {a['window_end']} | "
                f"loss={a['loss_prob']:.3f} | shock_overlap={ov}"
            )

    print(f"\nDiff ({p2_id} vs {p1_id}):")
    print(f"  changed_jobs={diff['changed_jobs']}")
    print(f"  added={diff['added_jobs']}, removed={diff['removed_jobs']}, newly_infeasible={diff['newly_infeasible']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
