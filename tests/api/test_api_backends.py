"""Run the full API & repository test suite against both SQLite and DynamoDB (moto, offline)."""
from __future__ import annotations

import json
import re
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from server.api.main import create_app, handler
from server.api.worker import LambdaAsyncRunWorker, ThreadRunWorker, get_run_worker
from server.db import AuditImmutableError, ToolCallRecord, get_repository


@pytest.fixture(params=["sqlite", "dynamodb"])
def api_client(request, tmp_path, monkeypatch):
    backend = request.param
    monkeypatch.setenv("HELIOS_APPROVER_TOKEN", "test-secret-token")
    monkeypatch.setenv("HELIOS_RUN_WORKER", "thread")
    monkeypatch.setenv("HELIOS_SNAPSHOT_DIR", "data/snapshots/day1")
    monkeypatch.setenv("HELIOS_SNAPSHOT_FILENAME", "day1_fixture.json")
    monkeypatch.delenv("HELIOS_ALLOW_NON_TRAIN", raising=False)
    if backend == "sqlite":
        monkeypatch.setenv("HELIOS_DB_BACKEND", "sqlite")
        monkeypatch.setenv("HELIOS_SQLITE_PATH", str(tmp_path / "test.sqlite"))
        repo = get_repository()
        app = create_app(repo=repo)
        yield TestClient(app), repo
    else:
        with mock_aws():
            monkeypatch.setenv("HELIOS_DB_BACKEND", "dynamodb")
            monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
            monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
            monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
            repo = get_repository()
            repo.ensure_tables()  # type: ignore[attr-defined]
            app = create_app(repo=repo)
            yield TestClient(app), repo


def test_full_api_lifecycle_both_backends(api_client, monkeypatch):
    client, repo = api_client

    # 1. Health
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # 2. No live mode: missing both as_of and X-Replay-Session -> 422 (and logs error tool_call)
    r_nolive = client.get("/missions")
    assert r_nolive.status_code == 422
    assert "as_of or replay session required" in r_nolive.json()["detail"]

    # Naive datetime -> 422; 2024 as_of -> 403; HELIOS_ALLOW_NON_TRAIN=1 lifts 403
    assert client.get("/missions", params={"as_of": "2023-11-01T00:00:00"}).status_code == 422
    assert client.get("/missions", params={"as_of": "2024-06-01T00:00:00Z"}).status_code == 403
    monkeypatch.setenv("HELIOS_ALLOW_NON_TRAIN", "1")
    r_missions = client.get("/missions", params={"as_of": "2024-06-01T00:00:00Z"})
    assert r_missions.status_code == 200
    assert {m["mission_id"]: m["target"] for m in r_missions.json()["result"]["missions"]} == {
        "mars-demo": "mars",
        "earth-demo": "earth",
        "moon-demo": "moon",
    }
    monkeypatch.delenv("HELIOS_ALLOW_NON_TRAIN", raising=False)

    # 3. Replay session + step + X-Replay-Session default as_of + /cmes obs_mode visibility
    r_rep_pub = client.post(
        "/replay",
        json={"session_id": "rep-pub", "start_clock": "2023-11-25T00:00:00Z", "obs_mode": "published", "obs_latency_h": 2.0},
    )
    assert r_rep_pub.status_code == 200
    assert r_rep_pub.json()["result"]["session_id"] == "rep-pub"

    # Mars IPS published on 2023-12-08 is hidden at 2023-11-25 in published mode
    r_cmes_pub = client.get("/cmes", headers={"X-Replay-Session": "rep-pub"})
    assert r_cmes_pub.status_code == 200
    assert r_cmes_pub.json()["as_of"] == "2023-11-25T00:00:00+00:00"
    shocks_pub = [s["activity_id"] for c in r_cmes_pub.json()["result"]["cmes"] for s in c["linked_shocks"]]
    assert "2023-11-22T12:00:00-IPS-001" not in shocks_pub

    # Idealized mode at 2023-11-25 makes the Mars IPS visible
    client.post(
        "/replay",
        json={"session_id": "rep-ideal", "start_clock": "2023-11-25T00:00:00Z", "obs_mode": "idealized"},
    )
    r_cmes_ideal = client.get("/cmes", headers={"X-Replay-Session": "rep-ideal"})
    assert r_cmes_ideal.status_code == 200
    shocks_ideal = [s["activity_id"] for c in r_cmes_ideal.json()["result"]["cmes"] for s in c["linked_shocks"]]
    assert "2023-11-22T12:00:00-IPS-001" in shocks_ideal

    # An analysis published after as_of never appears in /cmes (at 2023-11-23T00:00Z, the 2023-11-23T17:30Z analysis is hidden)
    r_cmes_early = client.get("/cmes", params={"as_of": "2023-11-23T00:00:00Z"})
    assert r_cmes_early.status_code == 200
    for c in r_cmes_early.json()["result"]["cmes"]:
        if c["latest_analysis"] is not None:
            assert c["latest_analysis"]["submission_time"] <= "2023-11-23T00:00:00+00:00"

    # Replay step advances default as_of
    r_step = client.post("/replay/rep-pub/step", json={"hours": 12.0})
    assert r_step.status_code == 200
    assert r_step.json()["as_of"] == "2023-11-25T12:00:00+00:00"
    r_m_step = client.get("/missions", headers={"X-Replay-Session": "rep-pub"})
    assert r_m_step.status_code == 200
    assert r_m_step.json()["as_of"] == "2023-11-25T12:00:00+00:00"
    assert client.get("/replay/rep-pub").json()["result"]["replay_session"]["as_of"] == "2023-11-25T12:00:00+00:00"

    # 4. /geometry: missing de440s.bsp -> 503 and logs error tool_call
    def _raise_missing(*args, **kwargs):
        raise FileNotFoundError("data/ephemeris/de440s.bsp not found")

    monkeypatch.setattr("server.api.main.compute_geometry_series", _raise_missing)
    r_geom_err = client.get(
        "/geometry",
        params={"mission": "mars-demo", "start": "2023-11-20T00:00:00Z", "end": "2023-11-21T00:00:00Z", "step_min": 60},
        headers={"X-Replay-Session": "rep-pub"},
    )
    assert r_geom_err.status_code == 503
    assert "de440s.bsp" in r_geom_err.json()["detail"]

    # 5. Plan + status events + approval + tool_calls?plan_id=
    r = client.post(
        "/plans",
        json={"plan_id": "plan-1", "mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z", "plan_json": {"jobs": 5}},
    )
    assert r.status_code == 200
    tc_create = r.json()["tool_call_id"]

    # Auth: 401 missing, 403 wrong, 503 unset
    assert client.post("/plans/plan-1/approve", json={"approver": "alice"}).status_code == 401
    assert (
        client.post(
            "/plans/plan-1/approve",
            json={"approver": "alice"},
            headers={"Authorization": "Bearer wrong"},
        ).status_code
        == 403
    )
    monkeypatch.delenv("HELIOS_APPROVER_TOKEN", raising=False)
    assert (
        client.post(
            "/plans/plan-1/approve",
            json={"approver": "alice"},
            headers={"Authorization": "Bearer test-secret-token"},
        ).status_code
        == 503
    )
    monkeypatch.setenv("HELIOS_APPROVER_TOKEN", "test-secret-token")

    r_app = client.post(
        "/plans/plan-1/approve",
        json={"approver": "alice", "comment": "Looks safe"},
        headers={"Authorization": "Bearer test-secret-token"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["result"]["status"] == "approved"

    r_rej = client.post(
        "/plans/plan-1/reject",
        json={"approver": "bob", "comment": "Hold"},
        headers={"X-Approver-Token": "test-secret-token"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["result"]["status"] == "rejected"

    # tool_calls filtered by plan_id + error rows written for failures
    r_tcs = client.get("/tool_calls", params={"plan_id": "plan-1"})
    assert r_tcs.status_code == 200
    items = r_tcs.json()["items"]
    assert any(i["tool_call_id"] == tc_create and i["status"] == "ok" and i["output_hash"] for i in items)
    assert any(i["status"] == "error" for i in items)

    all_tcs = client.get("/tool_calls").json()["items"]
    assert any(i["tool_name"] == "get_geometry" and i["status"] == "error" for i in all_tcs)
    assert any(i["tool_name"] == "list_missions" and i["status"] == "error" for i in all_tcs)

    # Audit tables are write-once
    with pytest.raises(AuditImmutableError):
        repo.put_tool_call(ToolCallRecord(**items[0]))
    with pytest.raises(AuditImmutableError):
        repo.put_plan_status_event(repo.list_plan_status_events("plan-1")[0])
    with pytest.raises(AuditImmutableError):
        repo.put_approval(repo.list_approvals("plan-1")[0])

    # 6. Async POST /runs -> ThreadRunWorker updates run table
    r_run = client.post("/runs", json={"mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z", "cme_id": "cme-1"})
    assert r_run.status_code == 202
    run_id = r_run.json()["result"]["run_id"]
    final_run = None
    for _ in range(40):
        rr = client.get(f"/runs/{run_id}")
        if rr.json()["status"] == "completed":
            final_run = rr.json()
            break
        time.sleep(0.025)
    assert final_run is not None and final_run["progress"] == 1.0

    # 7. Config & Ensemble metadata
    assert (
        client.put(
            "/config/risk_weights",
            json={"version": "v0", "as_of": "2023-11-01T00:00:00Z", "payload": {"k_geom": 0.85}},
        ).status_code
        == 200
    )
    assert client.get("/config/risk_weights", params={"version": "v0"}).json()["payload"]["k_geom"] == 0.85
    assert (
        client.post(
            "/ensembles",
            json={
                "ensemble_id": "ens-1",
                "cme_id": "cme-1",
                "target": "earth",
                "as_of": "2023-11-01T00:00:00Z",
                "n_members": 1000,
                "seed": 0,
                "s3_uri": "s3://helios-artifacts/ensembles/ens-1.npz",
            },
        ).status_code
        == 200
    )
    assert client.get("/ensembles/ens-1").json()["s3_uri"] == "s3://helios-artifacts/ensembles/ens-1.npz"


def test_lambda_async_run_worker_and_handler_skips_non_queued(tmp_path, monkeypatch):
    class FakeLambdaClient:
        def __init__(self) -> None:
            self.calls: list[dict] = []

        def invoke(self, **kwargs):
            self.calls.append(kwargs)
            return {"StatusCode": 202}

    assert isinstance(get_run_worker("thread"), ThreadRunWorker)
    assert isinstance(get_run_worker("lambda"), LambdaAsyncRunWorker)

    monkeypatch.setenv("HELIOS_DB_BACKEND", "sqlite")
    monkeypatch.setenv("HELIOS_SQLITE_PATH", str(tmp_path / "lambda_run.sqlite"))
    repo = get_repository()
    fake_lambda = FakeLambdaClient()
    worker = LambdaAsyncRunWorker(function_name="helios-api-test", lambda_client=fake_lambda)
    client = TestClient(create_app(repo=repo, worker=worker))

    r = client.post("/runs", json={"mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z", "cme_id": "cme-9"})
    assert r.status_code == 202
    run_id = r.json()["result"]["run_id"]
    event_payload = json.loads(fake_lambda.calls[0]["Payload"].decode("utf-8"))

    # First invocation executes queued run
    assert handler(event_payload, None, repo=repo) == {"status": "ok", "run_id": run_id}
    assert client.get(f"/runs/{run_id}").json()["status"] == "completed"

    # Second invocation skips because status is no longer "queued"
    skipped = handler(event_payload, None, repo=repo)
    assert skipped["status"] == "skipped"
    assert skipped["run_id"] == run_id


def test_sam_template_capacity_and_event_invoke_config():
    tpl = Path("deploy/template.yaml").read_text(encoding="utf-8")
    rcu_match = re.search(r"ReadCapacityUnits:\s*\n\s*Type:\s*Number\s*\n\s*Default:\s*(\d+)", tpl)
    wcu_match = re.search(r"WriteCapacityUnits:\s*\n\s*Type:\s*Number\s*\n\s*Default:\s*(\d+)", tpl)
    assert rcu_match and wcu_match
    n_provisioned = len(re.findall(r"ProvisionedThroughput:", tpl))
    assert n_provisioned == 9
    assert n_provisioned * int(rcu_match.group(1)) == 9
    assert n_provisioned * int(wcu_match.group(1)) == 9
    assert "MaximumRetryAttempts: 0" in tpl


def test_deploy_check_no_2024_guard(tmp_path):
    from deploy.check_no_2024 import check_packaged_snapshots

    (tmp_path / "train").mkdir()
    (tmp_path / "day1").mkdir()
    (tmp_path / "train" / "donki_snapshot.json").write_text(
        json.dumps({"cmes": [{"start_time": "2023-11-01T00:00:00Z"}], "cme_analyses": [], "ips": []}),
        encoding="utf-8",
    )
    check_packaged_snapshots(tmp_path)

    (tmp_path / "full").mkdir()
    with pytest.raises(RuntimeError, match="Disallowed snapshot directory"):
        check_packaged_snapshots(tmp_path)
    (tmp_path / "full").rmdir()

    (tmp_path / "train" / "donki_snapshot.json").write_text(
        json.dumps({"cmes": [{"start_time": "2024-05-10T00:00:00Z"}], "cme_analyses": [], "ips": []}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="2024 record detected"):
        check_packaged_snapshots(tmp_path)
