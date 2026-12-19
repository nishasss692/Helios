"""Run the full API & repository test suite against both SQLite and DynamoDB (moto, offline)."""
from __future__ import annotations

import time

import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from server.api.main import create_app
from server.db import AuditImmutableError, get_repository


@pytest.fixture(params=["sqlite", "dynamodb"])
def api_client(request, tmp_path, monkeypatch):
    backend = request.param
    monkeypatch.setenv("HELIOS_APPROVER_TOKEN", "test-secret-token")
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


def test_full_api_lifecycle_both_backends(api_client):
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
    tc_create = r.json()["tool_call_id"]

    # Unauthorized approval rejected
    r_unauth = client.post("/plans/plan-1/approve", json={"approver": "alice"}, headers={"X-Approver-Token": "wrong"})
    assert r_unauth.status_code == 401

    # Authorized approval succeeds
    r_app = client.post(
        "/plans/plan-1/approve",
        json={"approver": "alice", "comment": "Looks safe"},
        headers={"X-Approver-Token": "test-secret-token"},
    )
    assert r_app.status_code == 200
    assert r_app.json()["status"] == "approved"

    r_get = client.get("/plans/plan-1")
    assert r_get.status_code == 200
    assert r_get.json()["plan"]["status"] == "approved"
    assert [e["status"] for e in r_get.json()["status_events"]] == ["pending", "approved"]
    assert len(r_get.json()["approvals"]) == 1

    # tool_calls filtered by plan_id (exercises DynamoDB GSI by_plan_id)
    r_tcs = client.get("/tool_calls", params={"plan_id": "plan-1"})
    assert r_tcs.status_code == 200
    assert r_tcs.json()["count"] == 2
    assert {i["tool_call_id"] for i in r_tcs.json()["items"]} >= {tc_create}

    # Audit tables are write-once
    existing_tc = repo.list_tool_calls(plan_id="plan-1")[0]
    with pytest.raises(AuditImmutableError):
        repo.put_tool_call(existing_tc)
    existing_evt = repo.list_plan_status_events("plan-1")[0]
    with pytest.raises(AuditImmutableError):
        repo.put_plan_status_event(existing_evt)
    existing_app = repo.list_approvals("plan-1")[0]
    with pytest.raises(AuditImmutableError):
        repo.put_approval(existing_app)

    # 3. Async POST /runs -> ThreadRunWorker updates run table
    r_run = client.post("/runs", json={"mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z", "cme_id": "cme-1"})
    assert r_run.status_code == 202
    run_id = r_run.json()["run_id"]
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

    # 4. Replay session
    r_rep = client.post(
        "/replay",
        json={"session_id": "rep-1", "cme_id": "cme-1", "as_of": "2023-11-01T00:00:00Z", "metadata": {"step": 1}},
    )
    assert r_rep.status_code == 200
    assert client.get("/replay/rep-1").json()["cme_id"] == "cme-1"

    # 5. Config version
    r_cfg = client.put("/config/risk_weights", json={"version": "v0", "payload": {"k_geom": 0.85}})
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


def test_deploy_check_no_2024_guard(tmp_path):
    import json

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
