"""Export offline Day-1 replay API responses into frontend/public/demo-data/*.json for VITE_DEMO_MODE=1."""
from __future__ import annotations

import json
import os
import tempfile
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from server.agents.crew import run_agent_crew
from server.agents.llm import RecordedLLM, RuleLLM
from server.api.main import create_app
from server.api.tool_registry import ServiceToolRegistry
from server.api.worker import make_run_record
from server.db.sqlite_repo import SQLiteRepository

CME_ID = "2023-11-22T21:36:00-CME-001"
CLOCK_1 = "2023-11-23T19:00:00+00:00"
CLOCK_2 = "2023-11-25T06:30:00+00:00"
GEOM_START = "2023-11-22T18:00:00Z"
GEOM_END = "2023-11-27T18:00:00Z"


def _write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, indent=2, default=str), encoding="utf-8")


def export_demo_data(out_dir: Path = Path("frontend/public/demo-data")) -> None:
    os.environ["HELIOS_SNAPSHOT_DIR"] = "data/snapshots/day1"
    os.environ["HELIOS_SNAPSHOT_FILENAME"] = "day1_fixture.json"
    os.environ.pop("HELIOS_ALLOW_NON_TRAIN", None)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        tmp_path = Path(tmp)
        os.environ["HELIOS_ARTIFACTS_DIR"] = str(tmp_path / "artifacts")
        repo = SQLiteRepository(tmp_path / "demo.sqlite")
        app = create_app(repo=repo)
        client = TestClient(app)
        registry = ServiceToolRegistry(app, repo)
        llm = RecordedLLM(fallback=RuleLLM())

        synthetic_queue = {
            "mission_id": "earth-demo",
            "as_of": CLOCK_1,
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

        sess = client.post(
            "/replay",
            json={
                "cme_id": CME_ID,
                "start_clock": CLOCK_1,
                "obs_mode": "latency",
                "obs_latency_h": 2.0,
            },
        ).json()["result"]
        sid = sess["session_id"]

        missions = client.get("/missions", params={"as_of": CLOCK_1}).json()["result"]
        geom_earth = client.get(
            "/geometry",
            params={"mission": "earth-demo", "start": GEOM_START, "end": GEOM_END, "step_min": 60, "as_of": CLOCK_1},
        ).json()["result"]
        geom_mars = client.get(
            "/geometry",
            params={"mission": "mars-demo", "start": GEOM_START, "end": GEOM_END, "step_min": 60, "as_of": CLOCK_1},
        ).json()["result"]
        orbit_earth = client.get(
            "/geometry",
            params={
                "mission": "earth-demo",
                "start": "2023-01-01T00:00:00Z",
                "end": "2023-12-31T00:00:00Z",
                "step_min": 1440,
                "as_of": CLOCK_1,
            },
        ).json()["result"]
        orbit_mars = client.get(
            "/geometry",
            params={
                "mission": "mars-demo",
                "start": "2022-02-13T00:00:00Z",
                "end": "2023-12-31T00:00:00Z",
                "step_min": 1440,
                "as_of": CLOCK_1,
            },
        ).json()["result"]
        bodies_state_1 = client.get("/bodies/state", params={"as_of": CLOCK_1}).json()["result"]
        bodies_state_2 = client.get("/bodies/state", params={"as_of": CLOCK_2}).json()["result"]
        results = client.get("/results").json()

        # Run 1 (Clock 1)
        run1_id = "run_demo_1"
        repo.put_run(make_run_record(run1_id, "earth-demo", CLOCK_1))
        res1 = run_agent_crew(
            run1_id, "earth-demo", CLOCK_1, CME_ID, synthetic_queue, registry, llm, repo,
            obs_mode="latency", obs_latency_h=2.0,
        )
        run1_events = [e.model_dump(mode="json") for e in repo.list_run_events(run1_id)]
        cmes_1 = client.get("/cmes", headers={"X-Replay-Session": sid}).json()["result"]
        plan1 = repo.get_plan(res1["plan_id"]).model_dump(mode="json")
        prior_ens_id = plan1["plan_json"]["ensemble_ids"][0]
        prior_meta = repo.get_ensemble_metadata(prior_ens_id).summary["ensemble_summary"]
        prior_track = client.get(
            f"/ensembles/{prior_ens_id}/track", params={"step_h": 2.0, "as_of": CLOCK_1}
        ).json()["result"]
        prior_points = client.get(
            f"/ensembles/{prior_ens_id}/points", params={"n": 500, "as_of": CLOCK_1}
        ).json()["result"]
        risk1_earth = client.get(
            "/risk",
            params={"mission": "earth-demo", "ensemble_ids": prior_ens_id, "start": GEOM_START, "end": GEOM_END, "as_of": CLOCK_1},
        ).json()["result"]
        risk1_mars = client.get(
            "/risk",
            params={"mission": "mars-demo", "ensemble_ids": prior_ens_id, "start": GEOM_START, "end": GEOM_END, "as_of": CLOCK_1},
        ).json()["result"]

        # Seek to Clock 2 and Run 2
        client.post(f"/replay/{sid}/seek", json={"clock": CLOCK_2})
        run2_id = "run_demo_2"
        repo.put_run(make_run_record(run2_id, "earth-demo", CLOCK_2))
        res2 = run_agent_crew(
            run2_id, "earth-demo", CLOCK_2, CME_ID, {**synthetic_queue, "as_of": CLOCK_2}, registry, llm, repo,
            obs_mode="latency", obs_latency_h=2.0, frozen_plan_id=res1["plan_id"],
        )
        run2_events = [e.model_dump(mode="json") for e in repo.list_run_events(run2_id)]
        cmes_2 = client.get("/cmes", headers={"X-Replay-Session": sid}).json()["result"]
        plan2 = repo.get_plan(res2["plan_id"]).model_dump(mode="json")
        post_ens_id = plan2["plan_json"]["ensemble_ids"][0]
        post_meta = repo.get_ensemble_metadata(post_ens_id).summary["ensemble_summary"]
        post_track = client.get(
            f"/ensembles/{post_ens_id}/track", params={"step_h": 2.0, "as_of": CLOCK_2}
        ).json()["result"]
        post_points = client.get(
            f"/ensembles/{post_ens_id}/points", params={"n": 500, "as_of": CLOCK_2}
        ).json()["result"]
        risk2_earth = client.get(
            "/risk",
            params={"mission": "earth-demo", "ensemble_ids": post_ens_id, "start": GEOM_START, "end": GEOM_END, "as_of": CLOCK_2},
        ).json()["result"]
        risk2_mars = client.get(
            "/risk",
            params={"mission": "mars-demo", "ensemble_ids": post_ens_id, "start": GEOM_START, "end": GEOM_END, "as_of": CLOCK_2},
        ).json()["result"]
        diff_2_vs_1 = client.get(f"/plans/{res2['plan_id']}/diff", params={"against": res1["plan_id"]}).json()

        all_tool_calls = {
            tc.tool_call_id: tc.model_dump(mode="json")
            for tc in repo.list_tool_calls()
        }

        _write_json(out_dir / "missions.json", missions)
        _write_json(out_dir / "geometry_earth.json", geom_earth)
        _write_json(out_dir / "geometry_mars.json", geom_mars)
        _write_json(
            out_dir / "geometry_orbits.json",
            {"earth": orbit_earth["geometry"], "mars": orbit_mars["geometry"]},
        )
        _write_json(out_dir / "results.json", results)
        _write_json(out_dir / "tool_calls.json", all_tool_calls)
        _write_json(
            out_dir / "clock_1.json",
            {
                "clock": CLOCK_1,
                "obs_mode": "latency",
                "obs_latency_h": 2.0,
                "bodies_state": bodies_state_1,
                "cmes": cmes_1,
                "ensemble": prior_meta,
                "track": prior_track,
                "points": prior_points,
                "risk": {"earth-demo": risk1_earth, "mars-demo": risk1_mars},
                "plan": plan1,
                "run": {"run_id": run1_id, "status": res1["status"], "result": res1, "events": run1_events},
            },
        )
        _write_json(
            out_dir / "clock_2.json",
            {
                "clock": CLOCK_2,
                "obs_mode": "latency",
                "obs_latency_h": 2.0,
                "bodies_state": bodies_state_2,
                "cmes": cmes_2,
                "ensemble": post_meta,
                "track": post_track,
                "points": post_points,
                "risk": {"earth-demo": risk2_earth, "mars-demo": risk2_mars},
                "plan": plan2,
                "diff_vs_prior": diff_2_vs_1,
                "run": {"run_id": run2_id, "status": res2["status"], "result": res2, "events": run2_events},
            },
        )
        _write_json(
            out_dir / "manifest.json",
            {
                "cme_id": CME_ID,
                "session_id": sid,
                "obs_mode": "latency",
                "obs_latency_h": 2.0,
                "clocks": [
                    {"id": "clock_1", "clock": CLOCK_1, "label": "2023-11-23T19:00Z (Prior)"},
                    {"id": "clock_2", "clock": CLOCK_2, "label": "2023-11-25T06:30Z (STEREO-A Latency)"},
                ],
                "observed_shocks": [
                    {
                        "id": "2023-11-25T07:59:00-IPS-001",
                        "location": "Earth",
                        "event_time": "2023-11-25T07:59:00+00:00",
                        "submission_time": "2023-11-25T09:00:00+00:00",
                    }
                ],
                "prior_ensemble_id": prior_ens_id,
                "posterior_ensemble_id": post_ens_id,
            },
        )
    print(f"Exported Day-1 demo data to {out_dir}")


if __name__ == "__main__":
    export_demo_data()
