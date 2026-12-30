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


def test_mars_ips_hidden_published_visible_idealized(api_client):
    client, _ = api_client
    client.post(
        "/replay",
        json={"session_id": "rep-pub", "start_clock": "2023-11-25T00:00:00Z", "obs_mode": "published", "obs_latency_h": 2.0},
    )
    r_pub = client.get("/cmes", headers={"X-Replay-Session": "rep-pub"})
    assert r_pub.status_code == 200
    shocks_pub = [s["activity_id"] for c in r_pub.json()["result"]["cmes"] for s in c["linked_shocks"]]
    assert "2023-11-22T12:00:00-IPS-001" not in shocks_pub

    client.post(
        "/replay",
        json={"session_id": "rep-ideal", "start_clock": "2023-11-25T00:00:00Z", "obs_mode": "idealized"},
    )
    r_ideal = client.get("/cmes", headers={"X-Replay-Session": "rep-ideal"})
    assert r_ideal.status_code == 200
    shocks_ideal = [s["activity_id"] for c in r_ideal.json()["result"]["cmes"] for s in c["linked_shocks"]]
    assert "2023-11-22T12:00:00-IPS-001" in shocks_ideal


def test_analysis_after_as_of_never_in_cmes(api_client):
    client, _ = api_client
    r = client.get("/cmes", params={"as_of": "2023-11-23T00:00:00Z"})
    assert r.status_code == 200
    for c in r.json()["result"]["cmes"]:
        if c["latest_analysis"] is not None:
            assert c["latest_analysis"]["submission_time"] <= "2023-11-23T00:00:00+00:00"


def test_as_of_validation_naive_422_2024_403_no_session_422(api_client, monkeypatch):
    client, _ = api_client
    r_none = client.get("/missions")
    assert r_none.status_code == 422
    assert "as_of or replay session required" in r_none.json()["detail"]

    assert client.get("/missions", params={"as_of": "2023-11-01T00:00:00"}).status_code == 422
    assert client.get("/missions", params={"as_of": "2024-06-01T00:00:00Z"}).status_code == 403

    monkeypatch.setenv("HELIOS_ALLOW_NON_TRAIN", "1")
    assert client.get("/missions", params={"as_of": "2024-06-01T00:00:00Z"}).status_code == 200


def test_replay_step_moves_clock_and_default_as_of(api_client):
    client, _ = api_client
    client.post(
        "/replay",
        json={"session_id": "rep-step", "start_clock": "2023-11-25T00:00:00Z", "obs_mode": "published"},
    )
    r1 = client.get("/missions", headers={"X-Replay-Session": "rep-step"})
    assert r1.status_code == 200
    assert r1.json()["as_of"] == "2023-11-25T00:00:00+00:00"

    r_step = client.post("/replay/rep-step/step", json={"hours": 12.0})
    assert r_step.status_code == 200
    assert r_step.json()["as_of"] == "2023-11-25T12:00:00+00:00"

    r2 = client.get("/missions", headers={"X-Replay-Session": "rep-step"})
    assert r2.status_code == 200
    assert r2.json()["as_of"] == "2023-11-25T12:00:00+00:00"


def test_every_audited_endpoint_writes_tool_call_including_failures(api_client, monkeypatch):
    client, repo = api_client

    # Failing request: missing as_of/session -> 422, still writes tool_call(status='error')
    assert client.get("/missions").status_code == 422
    # Failing request: missing de440s.bsp -> 503, still writes tool_call(status='error')
    with monkeypatch.context() as m:
        m.setattr(
            "server.api.main.compute_geometry_series",
            lambda *a, **k: (_ for _ in ()).throw(FileNotFoundError("de440s.bsp missing")),
        )
        assert (
            client.get(
                "/geometry",
                params={
                    "mission": "mars-demo",
                    "start": "2023-11-20T00:00:00Z",
                    "end": "2023-11-21T00:00:00Z",
                    "as_of": "2023-11-20T00:00:00Z",
                },
            ).status_code
            == 503
        )

    # Succeeding requests across all audited endpoints
    assert client.get("/missions", params={"as_of": "2023-11-01T00:00:00Z"}).status_code == 200
    assert client.get("/cmes", params={"as_of": "2023-11-25T00:00:00Z"}).status_code == 200
    assert (
        client.post("/replay", json={"session_id": "s1", "start_clock": "2023-11-20T00:00:00Z"}).status_code
        == 200
    )
    assert client.get("/replay/s1").status_code == 200
    assert client.post("/replay/s1/step", json={"hours": 1.0}).status_code == 200
    assert (
        client.post(
            "/plans",
            json={
                "queue": {
                    "mission_id": "earth-demo",
                    "as_of": "2023-11-01T00:00:00Z",
                    "jobs": [
                        {
                            "id": "j1",
                            "type": "critical_command",
                            "size_mb": 50.0,
                            "value": 100.0,
                            "earliest_start": "2023-11-01T00:00:00Z",
                            "deadline": "2023-11-01T10:00:00Z",
                            "max_loss_prob": 0.05,
                        }
                    ],
                },
                "ensemble_ids": [],
            },
        ).status_code
        == 200
    )
    p1_id = client.get("/tool_calls").json()["items"][-1]["plan_id"]
    assert (
        client.post(
            f"/plans/{p1_id}/approve",
            json={"approver": "alice"},
            headers={"Authorization": "Bearer test-secret-token"},
        ).status_code
        == 200
    )
    assert (
        client.post("/runs", json={"mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z"}).status_code
        == 202
    )
    assert (
        client.put("/config/risk", json={"version": "v0", "as_of": "2023-11-01T00:00:00Z", "payload": {}}).status_code
        == 200
    )
    assert (
        client.post(
            "/ensembles",
            json={
                "cme_id": "2023-11-22T21:36:00-CME-001",
                "target": "earth",
                "n": 20,
                "seed": 0,
                "as_of": "2023-11-23T19:00:00Z",
            },
        ).status_code
        in (200, 503)
    )

    tcs = repo.list_tool_calls()
    names_statuses = {(t.tool_name, t.status) for t in tcs}
    assert ("list_missions", "error") in names_statuses
    assert ("get_geometry", "error") in names_statuses
    for expected in (
        "list_missions",
        "list_cmes",
        "create_replay",
        "get_replay",
        "step_replay",
        "create_plan",
        "plan_approved",
        "create_run",
        "put_config",
    ):
        assert (expected, "ok") in names_statuses


def test_handler_skips_non_queued_run(tmp_path, monkeypatch):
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

    assert handler(event_payload, None, repo=repo) == {"status": "ok", "run_id": run_id}
    assert client.get(f"/runs/{run_id}").json()["status"] == "completed"

    skipped = handler(event_payload, None, repo=repo)
    assert skipped["status"] == "skipped"
    assert skipped["run_id"] == run_id


def test_plan_status_vocabulary_auth_and_async_worker(api_client, monkeypatch):
    client, repo = api_client
    r = client.post(
        "/plans",
        json={
            "queue": {
                "mission_id": "earth-demo",
                "as_of": "2023-11-01T00:00:00Z",
                "jobs": [
                    {
                        "id": "j1",
                        "type": "critical_command",
                        "size_mb": 50.0,
                        "value": 100.0,
                        "earliest_start": "2023-11-01T00:00:00Z",
                        "deadline": "2023-11-01T10:00:00Z",
                        "max_loss_prob": 0.05,
                    }
                ],
            },
            "ensemble_ids": [],
        },
    )
    assert r.status_code == 200
    pid = r.json()["result"]["plan"]["plan_id"]
    assert r.json()["result"]["plan"]["status"] == "proposed"

    assert client.post(f"/plans/{pid}/approve", json={"approver": "alice"}).status_code == 401
    assert (
        client.post(f"/plans/{pid}/approve", json={"approver": "alice"}, headers={"Authorization": "Bearer wrong"}).status_code
        == 403
    )
    monkeypatch.delenv("HELIOS_APPROVER_TOKEN", raising=False)
    assert (
        client.post(
            f"/plans/{pid}/approve", json={"approver": "alice"}, headers={"Authorization": "Bearer test-secret-token"}
        ).status_code
        == 503
    )
    monkeypatch.setenv("HELIOS_APPROVER_TOKEN", "test-secret-token")

    assert (
        client.post(
            f"/plans/{pid}/approve",
            json={"approver": "alice"},
            headers={"Authorization": "Bearer test-secret-token"},
        ).json()["result"]["status"]
        == "approved"
    )
    assert (
        client.post(
            f"/plans/{pid}/reject",
            json={"approver": "bob"},
            headers={"X-Approver-Token": "test-secret-token"},
        ).json()["result"]["status"]
        == "rejected"
    )
    events = client.get(f"/plans/{pid}").json()["status_events"]
    assert [e["status"] for e in events] == ["proposed", "approved", "rejected"]

    # Audit immutability
    items = client.get("/tool_calls", params={"plan_id": pid}).json()["items"]
    with pytest.raises(AuditImmutableError):
        repo.put_tool_call(ToolCallRecord(**items[0]))

    # ThreadRunWorker completes run
    r_run = client.post("/runs", json={"mission_id": "earth-demo", "as_of": "2023-11-01T00:00:00Z", "cme_id": "cme-1"})
    run_id = r_run.json()["result"]["run_id"]
    final_run = None
    for _ in range(40):
        rr = client.get(f"/runs/{run_id}")
        if rr.json()["status"] == "completed":
            final_run = rr.json()
            break
        time.sleep(0.025)
    assert final_run is not None and final_run["progress"] == 1.0


def test_sam_template_capacity_and_event_invoke_config():
    tpl = Path("deploy/template.yaml").read_text(encoding="utf-8")
    rcu_match = re.search(r"ReadCapacityUnits:\s*\n\s*Type:\s*Number\s*\n\s*Default:\s*(\d+)", tpl)
    wcu_match = re.search(r"WriteCapacityUnits:\s*\n\s*Type:\s*Number\s*\n\s*Default:\s*(\d+)", tpl)
    assert rcu_match and wcu_match
    n_provisioned = len(re.findall(r"ProvisionedThroughput:", tpl))
    assert n_provisioned == 10
    assert n_provisioned * int(rcu_match.group(1)) == 10
    assert n_provisioned * int(wcu_match.group(1)) == 10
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


def test_replay_seek_and_2024_guard(api_client):
    client, _ = api_client
    r_rep = client.post(
        "/replay",
        json={
            "cme_id": "2023-11-22T21:36:00-CME-001",
            "start_clock": "2023-11-23T19:00:00Z",
            "obs_mode": "latency",
            "obs_latency_h": 2.0,
        },
    )
    assert r_rep.status_code == 200
    sid = r_rep.json()["result"]["session_id"]

    r_seek = client.post(f"/replay/{sid}/seek", json={"clock": "2023-11-25T06:30:00Z"})
    assert r_seek.status_code == 200
    assert r_seek.json()["result"]["as_of"].startswith("2023-11-25T06:30:00")

    r_2024 = client.post(f"/replay/{sid}/seek", json={"clock": "2024-05-10T00:00:00Z"})
    assert r_2024.status_code == 403

    r_naive = client.post(f"/replay/{sid}/seek", json={"clock": "2023-11-25T06:30:00"})
    assert r_naive.status_code == 422


def test_results_endpoint_no_2024(api_client):
    client, _ = api_client
    res = client.get("/results")
    assert res.status_code == 200
    body = res.json()
    assert body["has_final_2024"] is False
    assert "No final 2024" in body["message"]
    assert len(body["limitations"]) >= 4


def test_ensemble_track_and_points_day1(api_client, monkeypatch):
    from pathlib import Path

    if not Path("data/ephemeris/de440s.bsp").exists():
        pytest.skip("data/ephemeris/de440s.bsp missing")
    client, _ = api_client
    monkeypatch.setenv("HELIOS_SNAPSHOT_DIR", "data/snapshots/day1")
    monkeypatch.setenv("HELIOS_SNAPSHOT_FILENAME", "day1_fixture.json")

    r_ens = client.post(
        "/ensembles",
        json={
            "cme_id": "2023-11-22T21:36:00-CME-001",
            "target": "earth",
            "n": 500,
            "seed": 0,
            "as_of": "2023-11-23T19:00:00Z",
        },
    )
    assert r_ens.status_code == 200
    ens_id = r_ens.json()["result"]["ensemble"]["ensemble_id"]

    r_track = client.get(
        f"/ensembles/{ens_id}/track",
        params={"step_h": 6.0, "as_of": "2023-11-23T19:00:00Z"},
    )
    assert r_track.status_code == 200
    tr = r_track.json()["result"]
    assert tr["launch_time"]
    assert "lon_deg" in tr["direction"]
    assert len(tr["track"]) >= 2
    for row in tr["track"]:
        assert row["r_p05_au"] <= row["r_p50_au"] <= row["r_p95_au"]

    r_pts = client.get(
        f"/ensembles/{ens_id}/points",
        params={"n": 100, "as_of": "2023-11-23T19:00:00Z"},
    )
    assert r_pts.status_code == 200
    pts = r_pts.json()["result"]
    assert pts["count"] == 100
    assert len(pts["points"]) == 100
    assert "arrival_time" in pts["points"][0]
    assert "v0_kms" in pts["points"][0]


def test_bodies_state_endpoint(api_client):
    from pathlib import Path

    if not Path("data/ephemeris/de440s.bsp").exists():
        pytest.skip("data/ephemeris/de440s.bsp missing")
    client, _ = api_client
    r_ok = client.get("/bodies/state", params={"as_of": "2023-11-23T19:00:00Z"})
    assert r_ok.status_code == 200
    res = r_ok.json()["result"]
    assert 29.2 <= res["bodies"]["earth"]["speed_kms"] <= 30.3
    assert 21.9 <= res["bodies"]["mars"]["speed_kms"] <= 26.5
    assert res["earth_mars_distance_au"] > 1.0

    r_2024 = client.get("/bodies/state", params={"as_of": "2024-05-10T00:00:00Z"})
    assert r_2024.status_code == 403
