"""Tests for engine-wired API endpoints (offline, deterministic, SQLite + DynamoDB)."""
from __future__ import annotations

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from moto import mock_aws

from server.api.main import create_app
from server.db import get_repository

HAS_DE440S = Path("data/ephemeris/de440s.bsp").exists()
SKIP_EPH_REASON = "data/ephemeris/de440s.bsp absent; skipping ephemeris-dependent API test"
CME_ID = "2023-11-22T21:36:00-CME-001"
STA_IPS_ID = "2023-11-25T04:30:00-IPS-001"


@pytest.fixture(params=["sqlite", "dynamodb"])
def engine_client(request, tmp_path, monkeypatch):
    backend = request.param
    monkeypatch.setenv("HELIOS_APPROVER_TOKEN", "test-secret-token")
    monkeypatch.setenv("HELIOS_SNAPSHOT_DIR", "data/snapshots/day1")
    monkeypatch.setenv("HELIOS_SNAPSHOT_FILENAME", "day1_fixture.json")
    monkeypatch.setenv("HELIOS_ARTIFACTS_DIR", str(tmp_path / "artifacts"))
    monkeypatch.delenv("HELIOS_ALLOW_NON_TRAIN", raising=False)
    monkeypatch.delenv("HELIOS_ARTIFACTS_BUCKET", raising=False)
    if backend == "sqlite":
        monkeypatch.setenv("HELIOS_DB_BACKEND", "sqlite")
        monkeypatch.setenv("HELIOS_SQLITE_PATH", str(tmp_path / "engine.sqlite"))
        repo = get_repository()
        yield TestClient(create_app(repo=repo)), repo
    else:
        with mock_aws():
            monkeypatch.setenv("HELIOS_DB_BACKEND", "dynamodb")
            monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
            monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
            monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
            repo = get_repository()
            repo.ensure_tables()  # type: ignore[attr-defined]
            yield TestClient(create_app(repo=repo)), repo


def _sample_queue(as_of: str = "2023-11-23T19:00:00Z") -> dict:
    return {
        "mission_id": "earth-demo",
        "as_of": as_of,
        "jobs": [
            {
                "id": "CMD-EARLY",
                "type": "critical_command",
                "size_mb": 50.0,
                "value": 100.0,
                "earliest_start": "2023-11-24T00:00:00Z",
                "deadline": "2023-11-24T12:00:00Z",
                "max_loss_prob": 0.05,
            },
            {
                "id": "SCI-STRADDLE",
                "type": "science_downlink",
                "size_mb": 100.0,
                "value": 80.0,
                "earliest_start": "2023-11-25T04:00:00Z",
                "deadline": "2023-11-26T16:00:00Z",
                "max_loss_prob": 0.15,
            },
        ],
    }


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_same_inputs_give_same_ensemble_id_and_plan_id(engine_client):
    client, _ = engine_client
    payload = {"cme_id": CME_ID, "target": "earth", "n": 200, "seed": 0, "as_of": "2023-11-23T19:00:00Z"}
    r1 = client.post("/ensembles", json=payload)
    r2 = client.post("/ensembles", json=payload)
    assert r1.status_code == 200 and r2.status_code == 200
    assert r1.json()["result"]["cached"] is False
    assert r2.json()["result"]["cached"] is True
    eid = r1.json()["result"]["ensemble"]["ensemble_id"]
    assert eid == r2.json()["result"]["ensemble"]["ensemble_id"]

    p_req = {"queue": _sample_queue(), "ensemble_ids": [eid], "risk_aversion": 0.25, "seed": 0}
    p1 = client.post("/plans", json=p_req)
    p2 = client.post("/plans", json=p_req)
    assert p1.status_code == 200 and p2.status_code == 200
    assert p1.json()["result"]["plan"]["plan_id"] == p2.json()["result"]["plan"]["plan_id"]


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_assimilate_409_before_usable_and_succeeds_after(engine_client):
    client, _ = engine_client
    r_ens = client.post(
        "/ensembles",
        json={"cme_id": CME_ID, "target": "earth", "n": 200, "seed": 0, "as_of": "2023-11-23T19:00:00Z"},
    )
    eid = r_ens.json()["result"]["ensemble"]["ensemble_id"]

    # At 2023-11-25T05:00Z under latency=2h (usable at 06:30Z), returns 409 with usable_at
    r_early = client.post(
        f"/ensembles/{eid}/assimilate",
        json={"observation_ips_id": STA_IPS_ID, "obs_mode": "latency", "obs_latency_h": 2.0, "as_of": "2023-11-25T05:00:00Z"},
    )
    assert r_early.status_code == 409
    assert "2023-11-25T06:30:00" in r_early.json()["detail"]["usable_at"]

    # At 2023-11-25T06:30Z, succeeds with prior_ref, ess, ess_before, ess_collapsed
    r_ok = client.post(
        f"/ensembles/{eid}/assimilate",
        json={"observation_ips_id": STA_IPS_ID, "obs_mode": "latency", "obs_latency_h": 2.0, "as_of": "2023-11-25T06:30:00Z"},
    )
    assert r_ok.status_code == 200
    res = r_ok.json()["result"]
    assert res["prior_ref"] == eid
    assert "ess" in res and "ess_before" in res and "ess_collapsed" in res


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_plan_diff_including_newly_infeasible(engine_client):
    client, _ = engine_client
    q_ok = {
        "mission_id": "earth-demo",
        "as_of": "2023-11-23T19:00:00Z",
        "jobs": [
            {
                "id": "JOB-1",
                "type": "critical_command",
                "size_mb": 50.0,
                "value": 100.0,
                "earliest_start": "2023-11-24T00:00:00Z",
                "deadline": "2023-11-24T12:00:00Z",
                "max_loss_prob": 0.05,
            }
        ],
    }
    p_before = client.post("/plans", json={"queue": q_ok, "ensemble_ids": []}).json()["result"]["plan"]["plan_id"]

    # Add a moratorium covering JOB-1's entire window so it becomes infeasible in p_after
    q_mor = {
        **q_ok,
        "moratoria": [
            {
                "start": "2023-11-24T00:00:00Z",
                "end": "2023-11-24T12:00:00Z",
                "reason": "Test moratorium",
                "blocks": ["critical_command"],
            }
        ],
    }
    p_after = client.post("/plans", json={"queue": q_mor, "ensemble_ids": []}).json()["result"]["plan"]["plan_id"]

    diff = client.get(f"/plans/{p_after}/diff", params={"against": p_before})
    assert diff.status_code == 200
    assert diff.json()["result"]["newly_infeasible"] == ["JOB-1"]


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_frozen_jobs_unchanged_in_replan(engine_client):
    client, _ = engine_client
    r_ens = client.post(
        "/ensembles",
        json={"cme_id": CME_ID, "target": "earth", "n": 200, "seed": 0, "as_of": "2023-11-23T19:00:00Z"},
    )
    eid = r_ens.json()["result"]["ensemble"]["ensemble_id"]
    p1_res = client.post("/plans", json={"queue": _sample_queue(), "ensemble_ids": [eid]}).json()["result"]
    p1_id = p1_res["plan"]["plan_id"]
    cmd_before = next(a for a in p1_res["schedule_plan"]["assignments"] if a["job_id"] == "CMD-EARLY")

    # Assimilate at 2023-11-25T06:30Z and replan with frozen_plan_id=p1_id
    post_eid = client.post(
        f"/ensembles/{eid}/assimilate",
        json={"observation_ips_id": STA_IPS_ID, "obs_mode": "latency", "obs_latency_h": 2.0, "as_of": "2023-11-25T06:30:00Z"},
    ).json()["result"]["ensemble"]["ensemble_id"]
    p2_res = client.post(
        "/plans",
        json={
            "queue": _sample_queue("2023-11-25T06:30:00Z"),
            "ensemble_ids": [post_eid],
            "frozen_plan_id": p1_id,
            "as_of": "2023-11-25T06:30:00Z",
        },
    ).json()["result"]
    cmd_after = next(a for a in p2_res["schedule_plan"]["assignments"] if a["job_id"] == "CMD-EARLY")
    assert cmd_after == cmd_before


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_approval_gating_requires_approval_row(engine_client):
    client, _ = engine_client
    p_res = client.post("/plans", json={"queue": _sample_queue(), "ensemble_ids": []}).json()["result"]
    pid = p_res["plan"]["plan_id"]
    assert p_res["plan"]["status"] == "proposed"
    assert client.get(f"/plans/{pid}").json()["approvals"] == []

    # Without valid token, cannot reach approved
    assert client.post(f"/plans/{pid}/approve", json={"approver": "alice"}).status_code == 401
    assert client.get(f"/plans/{pid}").json()["plan"]["status"] == "proposed"

    # With valid token, approval row is created and status becomes approved
    assert (
        client.post(
            f"/plans/{pid}/approve",
            json={"approver": "alice"},
            headers={"Authorization": "Bearer test-secret-token"},
        ).status_code
        == 200
    )
    fetched = client.get(f"/plans/{pid}").json()
    assert fetched["plan"]["status"] == "approved"
    assert any(a["decision"] == "approved" for a in fetched["approvals"])


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_tool_calls_plan_id_returns_full_chain(engine_client):
    client, _ = engine_client
    eid = client.post(
        "/ensembles",
        json={"cme_id": CME_ID, "target": "earth", "n": 200, "seed": 0, "as_of": "2023-11-23T19:00:00Z"},
    ).json()["result"]["ensemble"]["ensemble_id"]
    post_eid = client.post(
        f"/ensembles/{eid}/assimilate",
        json={"observation_ips_id": STA_IPS_ID, "obs_mode": "latency", "obs_latency_h": 2.0, "as_of": "2023-11-25T06:30:00Z"},
    ).json()["result"]["ensemble"]["ensemble_id"]
    r_risk = client.get(
        "/risk",
        params={
            "mission": "earth-demo",
            "ensemble_ids": post_eid,
            "start": "2023-11-25T06:00:00Z",
            "end": "2023-11-27T00:00:00Z",
            "as_of": "2023-11-25T06:30:00Z",
        },
    )
    assert r_risk.status_code == 200
    assert r_risk.json()["config_version"] == "risk-v0"

    pid = client.post(
        "/plans",
        json={"queue": _sample_queue("2023-11-25T06:30:00Z"), "ensemble_ids": [post_eid], "as_of": "2023-11-25T06:30:00Z"},
    ).json()["result"]["plan"]["plan_id"]

    tcs = client.get("/tool_calls", params={"plan_id": pid}).json()["items"]
    tools = {t["tool_name"] for t in tcs}
    assert {"create_ensemble", "assimilate_ensemble", "compute_risk", "create_plan"} <= tools


def test_splits_guard_403_for_test_and_holdout(engine_client):
    client, _ = engine_client
    assert client.get("/missions", params={"as_of": "2024-06-01T00:00:00Z"}).status_code == 403
    assert client.get("/missions", params={"as_of": "2025-02-01T00:00:00Z"}).status_code == 403


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_posterior_ensemble_id_differs_for_different_observations(engine_client):
    client, _ = engine_client
    eid = client.post(
        "/ensembles",
        json={"cme_id": CME_ID, "target": "earth", "n": 200, "seed": 0, "as_of": "2023-11-23T19:00:00Z"},
    ).json()["result"]["ensemble"]["ensemble_id"]

    # Two different observations (STEREO-A vs Earth IPS) at 2023-12-09 (after both are published)
    p_sta = client.post(
        f"/ensembles/{eid}/assimilate",
        json={"observation_ips_id": STA_IPS_ID, "obs_mode": "published", "as_of": "2023-12-09T00:00:00Z"},
    )
    p_earth = client.post(
        f"/ensembles/{eid}/assimilate",
        json={"observation_ips_id": "2023-11-25T07:59:00-IPS-001", "obs_mode": "published", "as_of": "2023-12-09T00:00:00Z"},
    )
    assert p_sta.status_code == 200 and p_earth.status_code == 200
    assert p_sta.json()["result"]["ensemble"]["ensemble_id"] != p_earth.json()["result"]["ensemble"]["ensemble_id"]


@pytest.mark.skipif(not HAS_DE440S, reason=SKIP_EPH_REASON)
def test_s3_artifacts_bucket_roundtrip(tmp_path, monkeypatch):
    import boto3

    from server.api.artifacts import load_npz_arrays

    with mock_aws():
        monkeypatch.setenv("AWS_ACCESS_KEY_ID", "testing")
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "testing")
        monkeypatch.setenv("AWS_DEFAULT_REGION", "us-east-1")
        monkeypatch.setenv("HELIOS_DB_BACKEND", "sqlite")
        monkeypatch.setenv("HELIOS_SQLITE_PATH", str(tmp_path / "s3.sqlite"))
        monkeypatch.setenv("HELIOS_SNAPSHOT_DIR", "data/snapshots/day1")
        monkeypatch.setenv("HELIOS_SNAPSHOT_FILENAME", "day1_fixture.json")
        monkeypatch.setenv("HELIOS_ARTIFACTS_DIR", str(tmp_path / "local_art"))
        monkeypatch.setenv("HELIOS_ARTIFACTS_BUCKET", "helios-test-bucket")

        s3 = boto3.client("s3", region_name="us-east-1")
        s3.create_bucket(Bucket="helios-test-bucket")

        repo = get_repository()
        client = TestClient(create_app(repo=repo))
        r = client.post(
            "/ensembles",
            json={"cme_id": CME_ID, "target": "earth", "n": 100, "seed": 0, "as_of": "2023-11-23T19:00:00Z"},
        )
        assert r.status_code == 200
        eid = r.json()["result"]["ensemble"]["ensemble_id"]
        meta = client.get(f"/ensembles/{eid}").json()
        assert meta["s3_uri"].startswith("s3://helios-test-bucket/ensembles/")

        # Delete local file and verify load_npz_arrays downloads from S3
        Path(meta["local_path"]).unlink()
        arrays = load_npz_arrays(meta["local_path"], meta["s3_uri"], eid)
        assert "arrival_hours" in arrays and len(arrays["arrival_hours"]) == 100
