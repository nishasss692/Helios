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
from server.db import AuditImmutableError, get_repository


@pytest.fixture(params=["sqlite", "dynamodb"])
def api_client(request, tmp_path, monkeypatch):
    backend = request.param
    monkeypatch.setenv("HELIOS_APPROVER_TOKEN", "test-secret-token")
    monkeypatch.setenv("HELIOS_RUN_WORKER", "thread")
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

    # 2. Plan + status events + approval + tool_calls?plan_id=
    r = client.post(
        "/plans",
        json={"plan_id": "plan-1", "mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z", "plan_json": {"jobs": 5}},
    )
    assert r.status_code == 200
    body = r.json()
    assert {"tool_call_id", "tool", "as_of", "config_version", "result"} <= set(body.keys())
    assert body["tool"] == "create_plan"
    tc_create = body["tool_call_id"]

    # Auth: 401 when missing, 403 when wrong, 503 when HELIOS_APPROVER_TOKEN unset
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

    # Authorized approval via Authorization: Bearer succeeds
    r_app = client.post(
        "/plans/plan-1/approve",
        json={"approver": "alice", "comment": "Looks safe"},
        headers={"Authorization": "Bearer test-secret-token"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["result"]["status"] == "approved"

    # X-Approver-Token alias also works on reject
    r_rej = client.post(
        "/plans/plan-1/reject",
        json={"approver": "bob", "comment": "Hold"},
        headers={"X-Approver-Token": "test-secret-token"},
    )
    assert r_rej.status_code == 200
    assert r_rej.json()["result"]["status"] == "rejected"

    r_get = client.get("/plans/plan-1")
    assert r_get.status_code == 200
    assert r_get.json()["plan"]["status"] == "rejected"
    assert [e["status"] for e in r_get.json()["status_events"]] == ["pending", "approved", "rejected"]
    assert len(r_get.json()["approvals"]) == 2

    # tool_calls filtered by plan_id (exercises DynamoDB GSI by_plan_id), including failed auth attempts
    r_tcs = client.get("/tool_calls", params={"plan_id": "plan-1"})
    assert r_tcs.status_code == 200
    items = r_tcs.json()["items"]
    assert any(i["tool_call_id"] == tc_create and i["status"] == "ok" and i["output_hash"] for i in items)
    assert any(i["status"] == "error" for i in items)

    # Audit tables are write-once
    existing_tc = items[0]
    from server.db import ToolCallRecord

    with pytest.raises(AuditImmutableError):
        repo.put_tool_call(ToolCallRecord(**existing_tc))
    existing_evt = repo.list_plan_status_events("plan-1")[0]
    with pytest.raises(AuditImmutableError):
        repo.put_plan_status_event(existing_evt)
    existing_app = repo.list_approvals("plan-1")[0]
    with pytest.raises(AuditImmutableError):
        repo.put_approval(existing_app)

    # 3. Async POST /runs -> ThreadRunWorker updates run table
    r_run = client.post("/runs", json={"mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z", "cme_id": "cme-1"})
    assert r_run.status_code == 202
    run_id = r_run.json()["result"]["run_id"]
    final_run = None
    for _ in range(40):
        rr = client.get(f"/runs/{run_id}")
        assert rr.status_code == 200
        if rr.json()["status"] == "completed":
            final_run = rr.json()
            break
        time.sleep(0.025)
    assert final_run is not None
    assert final_run["progress"] == 1.0
    assert final_run["result"]["cme_id"] == "cme-1"

    # 4. Replay session & as_of validation (naive rejected 422, 2024 rejected 403)
    assert (
        client.post("/replay", json={"cme_id": "cme-1", "as_of": "2023-11-01T00:00:00"}).status_code == 422
    )
    assert (
        client.post("/replay", json={"cme_id": "cme-1", "as_of": "2024-01-01T00:00:00Z"}).status_code == 403
    )
    r_rep = client.post(
        "/replay",
        json={"session_id": "rep-1", "cme_id": "cme-1", "as_of": "2023-11-01T00:00:00Z", "metadata": {"step": 1}},
    )
    assert r_rep.status_code == 200
    assert client.get("/replay/rep-1").json()["cme_id"] == "cme-1"

    # 5. Config version
    r_cfg = client.put(
        "/config/risk_weights",
        json={"version": "v0", "as_of": "2023-11-01T00:00:00Z", "payload": {"k_geom": 0.85}},
    )
    assert r_cfg.status_code == 200
    assert client.get("/config/risk_weights", params={"version": "v0"}).json()["payload"]["k_geom"] == 0.85

    # 6. Ensemble metadata
    r_ens = client.post(
        "/ensembles",
        json={
            "ensemble_id": "ens-1",
            "cme_id": "cme-1",
            "target": "earth",
            "as_of": "2023-11-01T00:00:00Z",
            "n_members": 1000,
            "seed": 0,
            "s3_uri": "s3://helios-artifacts/ensembles/ens-1.npz",
            "summary": {"hit_prob": 0.8},
        },
    )
    assert r_ens.status_code == 200
    assert client.get("/ensembles/ens-1").json()["s3_uri"] == "s3://helios-artifacts/ensembles/ens-1.npz"


def test_lambda_async_run_worker_and_handler(tmp_path, monkeypatch):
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
    assert client.get(f"/runs/{run_id}").json()["status"] == "queued"

    assert len(fake_lambda.calls) == 1
    call = fake_lambda.calls[0]
    assert call["FunctionName"] == "helios-api-test"
    assert call["InvocationType"] == "Event"
    event_payload = json.loads(call["Payload"].decode("utf-8"))
    assert event_payload["helios_run_id"] == run_id

    # Simulate Lambda processing the non-HTTP event
    res = handler(event_payload, None, repo=repo)
    assert res == {"status": "ok", "run_id": run_id}
    final_row = client.get(f"/runs/{run_id}").json()
    assert final_row["status"] == "completed"
    assert final_row["progress"] == 1.0
    assert final_row["result"]["cme_id"] == "cme-9"


def test_sam_template_dynamodb_capacity_within_free_tier():
    tpl = Path("deploy/template.yaml").read_text(encoding="utf-8")
    rcu_match = re.search(r"ReadCapacityUnits:\s*\n\s*Type:\s*Number\s*\n\s*Default:\s*(\d+)", tpl)
    wcu_match = re.search(r"WriteCapacityUnits:\s*\n\s*Type:\s*Number\s*\n\s*Default:\s*(\d+)", tpl)
    assert rcu_match and wcu_match
    default_rcu = int(rcu_match.group(1))
    default_wcu = int(wcu_match.group(1))
    n_provisioned = len(re.findall(r"ProvisionedThroughput:", tpl))
    assert n_provisioned == 9  # 8 tables + 1 GSI
    total_rcu = n_provisioned * default_rcu
    total_wcu = n_provisioned * default_wcu
    assert total_rcu == 9 and total_rcu <= 25
    assert total_wcu == 9 and total_wcu <= 25


def test_deploy_check_no_2024_guard(tmp_path):
    from deploy.check_no_2024 import check_packaged_snapshots

    (tmp_path / "train").mkdir()
    (tmp_path / "day1").mkdir()
    (tmp_path / "train" / "donki_snapshot.json").write_text(
        json.dumps({"cmes": [{"start_time": "2023-11-01T00:00:00Z"}], "cme_analyses": [], "ips": []}),
        encoding="utf-8",
    )
    check_packaged_snapshots(tmp_path)

    # Disallowed directory (e.g. full/) fails
    (tmp_path / "full").mkdir()
    with pytest.raises(RuntimeError, match="Disallowed snapshot directory"):
        check_packaged_snapshots(tmp_path)
    (tmp_path / "full").rmdir()

    # 2024 record inside train fails
    (tmp_path / "train" / "donki_snapshot.json").write_text(
        json.dumps({"cmes": [{"start_time": "2024-05-10T00:00:00Z"}], "cme_analyses": [], "ips": []}),
        encoding="utf-8",
    )
    with pytest.raises(RuntimeError, match="2024 record detected"):
        check_packaged_snapshots(tmp_path)
