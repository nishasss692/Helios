import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest

from core.ingestion.config import PublicationLagConfig
from core.ingestion.donki import DonkiClient, DonkiClientError
from core.ingestion.loader import (
    EndpointUnavailableError,
    SplitGuardError,
    load_dataset,
    query_cme_analyses,
    query_cmes,
    query_flares,
    query_ips,
    query_seps,
    query_storms,
)
from core.ingestion.normalize import normalize_payloads
from core.ingestion.raw_store import load_raw_envelopes, save_raw_response
from core.ingestion.snapshot import (
    RateLimitBudgetStop,
    build_snapshot_from_api,
    build_snapshot_from_payloads,
    build_snapshot_from_raw,
)
from core.ingestion.snapshot import (
    main as snapshot_main,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "donki_sample.json"


def _sample_payloads() -> dict:
    return json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))


def test_normalize_explicit_nulls_and_preserves_all_cme_analyses():
    ds = normalize_payloads(_sample_payloads())
    assert len(ds.cmes) == 1
    cme = ds.cmes[0]
    assert cme.source_location is None  # empty string -> None
    assert cme.active_region_num is None

    # All 3 analyses (2 nested + 1 standalone) are preserved with their submission_time
    assert len(ds.cme_analyses) == 3
    first = ds.cme_analyses[0]
    assert first.latitude == 0.0  # 0.0 is NOT converted to None
    assert first.as_of_basis == "submission_time"
    assert cme.as_of_basis == "fallback_lag"
    assert len(first.enlil_list) == 2
    assert first.enlil_list[0].estimated_duration is None
    assert first.enlil_list[0].kp_90 is None
    assert first.enlil_list[0].kp_18 == 4
    assert ds.cme_analyses[2].latitude is None
    assert ds.cme_analyses[2].half_angle is None  # empty string -> None
    assert ds.flares[0].end_time is None


def test_as_of_filtering_never_leaks_later_analyses_or_events(tmp_path: Path):
    snap_dir = tmp_path / "snapshots"
    build_snapshot_from_payloads(_sample_payloads(), out_dir=snap_dir)
    test_lags = PublicationLagConfig(
        cme_lag_s=4 * 3600,
        cme_analysis_lag_s=4 * 3600,
        ips_lag_s=2 * 3600,
        flr_lag_s=3600,
        gst_lag_s=3 * 3600,
        sep_lag_s=3600,
    )

    # At 16:00Z on Nov 9:
    # - 14:00Z analysis is visible (submission_time <= 16:00Z), and only its 15:00Z Enlil run
    #   (not the 18:00Z Enlil run) is visible!
    # - CME (startTime 12:00Z, no submissionTime, test_lags 4h -> 16:00Z) is visible.
    # - FLR (beginTime 11:30Z, no submissionTime, test_lags 1h -> 12:30Z) is visible.
    # - SEP (eventTime 13:15Z, no submissionTime, test_lags 1h -> 14:15Z) is visible.
    t_early = datetime(2023, 11, 9, 16, 0, tzinfo=timezone.utc)
    analyses_early = query_cme_analyses(
        as_of=t_early,
        cme_id="2023-11-09T12:00:00-CME-001",
        snapshot_dir=snap_dir,
        offline=True,
        lag_config=test_lags,
    )
    assert [a.speed for a in analyses_early] == [650.0]
    assert len(analyses_early[0].enlil_list) == 1
    assert analyses_early[0].enlil_list[0].model_completion_time == datetime(
        2023, 11, 9, 15, 0, tzinfo=timezone.utc
    )
    assert len(query_cmes(as_of=t_early, snapshot_dir=snap_dir, offline=True, lag_config=test_lags)) == 1
    assert len(query_flares(as_of=t_early, snapshot_dir=snap_dir, offline=True, lag_config=test_lags)) == 1
    assert len(query_seps(as_of=t_early, snapshot_dir=snap_dir, offline=True, lag_config=test_lags)) == 1
    assert query_ips(as_of=t_early, snapshot_dir=snap_dir, offline=True, lag_config=test_lags) == []
    assert query_storms(as_of=t_early, snapshot_dir=snap_dir, offline=True, lag_config=test_lags) == []

    # At 10:00Z on Nov 12:
    # - GST (startTime 09:00Z, no submissionTime, test_lags 3h -> 12:00Z) is NOT visible yet!
    # - IPS (eventTime 06:10Z, no submissionTime, test_lags 2h -> 08:10Z) IS visible.
    t_mid = datetime(2023, 11, 12, 10, 0, tzinfo=timezone.utc)
    assert len(query_ips(as_of=t_mid, snapshot_dir=snap_dir, offline=True, lag_config=test_lags)) == 1
    assert query_storms(as_of=t_mid, snapshot_dir=snap_dir, offline=True, lag_config=test_lags) == []

    # At 12:30Z on Nov 12: GST is now visible, with only the 09:00Z Kp reading (not 15:00Z).
    t_gst = datetime(2023, 11, 12, 12, 30, tzinfo=timezone.utc)
    storms_gst = query_storms(as_of=t_gst, snapshot_dir=snap_dir, offline=True, lag_config=test_lags)
    assert len(storms_gst) == 1
    assert [k.kp_index for k in storms_gst[0].all_kp_index] == [5.33]

    # At 00:00Z on Nov 13: all 3 analyses, both Enlil runs, and both Kp readings are visible.
    t_late = datetime(2023, 11, 13, 0, 0, tzinfo=timezone.utc)
    ds_late = load_dataset(as_of=t_late, snapshot_dir=snap_dir, offline=True, lag_config=test_lags)
    assert len(ds_late.cme_analyses) == 3
    assert len(ds_late.cme_analyses[0].enlil_list) == 2
    assert len(ds_late.storms[0].all_kp_index) == 2


def test_missing_submission_time_uses_lag_not_raw_event_time(tmp_path: Path):
    """A record with event_time < as_of but event_time + lag > as_of must be excluded."""
    snap_dir = tmp_path / "snapshots"
    build_snapshot_from_payloads(_sample_payloads(), out_dir=snap_dir)

    # CME start_time is 12:00Z with no submission_time; default CME lag is 4h -> 16:00Z.
    # At 14:00Z, event_time < as_of, but lagged time (16:00Z) > as_of -> excluded.
    t_before_lag = datetime(2023, 11, 9, 14, 0, tzinfo=timezone.utc)
    assert query_cmes(as_of=t_before_lag, snapshot_dir=snap_dir, offline=True) == []


def test_as_of_rejects_naive_datetime(tmp_path: Path):
    with pytest.raises(ValueError, match="UTC"):
        load_dataset(as_of=datetime(2023, 11, 9, 16, 0), snapshot_dir=tmp_path, offline=True)


def test_offline_env_reads_only_snapshot_dir(monkeypatch, tmp_path: Path):
    raw_dir = tmp_path / "raw"
    snap_dir = tmp_path / "snapshots"
    payloads = _sample_payloads()
    save_raw_response(
        endpoint="CME",
        params={"startDate": "2023-11-09", "endDate": "2023-11-10", "api_key": "SECRET"},
        payload=payloads["CME"],
        raw_dir=raw_dir,
        fetched_at=datetime(2023, 11, 10, 0, 0, tzinfo=timezone.utc),
    )

    monkeypatch.setenv("HELIOS_OFFLINE", "1")
    with pytest.raises(FileNotFoundError):
        load_dataset(
            as_of=datetime(2023, 11, 10, 0, 0, tzinfo=timezone.utc),
            snapshot_dir=snap_dir,
            raw_dir=raw_dir,
        )


def test_raw_store_immutable_and_snapshot_deterministic_lf(tmp_path: Path):
    payloads = _sample_payloads()
    raw1 = tmp_path / "raw1"
    raw2 = tmp_path / "raw2"

    for ep, data in payloads.items():
        p = save_raw_response(
            endpoint=ep,
            params={"startDate": "2023-11-09", "endDate": "2023-11-12", "api_key": "SECRET"},
            payload=data,
            raw_dir=raw1,
            fetched_at=datetime(2023, 11, 12, 18, 0, tzinfo=timezone.utc),
        )
        assert "SECRET" not in p.read_text(encoding="utf-8")
        save_raw_response(
            endpoint=ep,
            params={"startDate": "2023-11-09", "endDate": "2023-11-12", "api_key": "SECRET"},
            payload=data,
            raw_dir=raw2,
            fetched_at=datetime(2023, 11, 13, 9, 0, tzinfo=timezone.utc),
        )

    assert len(load_raw_envelopes(raw1, endpoint="CME")) == 1
    snap1 = build_snapshot_from_raw(raw1, tmp_path / "s1")
    snap2 = build_snapshot_from_raw(raw2, tmp_path / "s2")

    b1 = snap1.read_bytes()
    b2 = snap2.read_bytes()
    assert b1 == b2
    assert b"\r\n" not in b1
    assert b"fetched_at" not in b1


def test_partial_snapshot_allowed_failure_writes_null_and_loader_raises(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)
    sample = _sample_payloads()

    def handler(request: httpx.Request) -> httpx.Response:
        ep = request.url.path.rsplit("/", 1)[-1]
        if ep == "FLR":
            return httpx.Response(404, json={"status": 404, "error": "Not Found"})
        return httpx.Response(200, json=sample[ep])

    client = DonkiClient(
        api_key="TEST",
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    snap_dir = tmp_path / "snaps"
    raw_dir = tmp_path / "raw"
    snap_path = build_snapshot_from_api(
        start_date="2023-11-01",
        end_date="2023-11-30",
        out_dir=snap_dir,
        raw_dir=raw_dir,
        client=client,
        allow_missing={"FLR"},
    )
    raw_json = json.loads(snap_path.read_text(encoding="utf-8"))
    assert raw_json["flares"] is None
    assert raw_json["fetch_status"]["FLR"] == "unavailable_http_404"
    assert raw_json["fetch_status"]["CME"] == "ok"

    t_late = datetime(2023, 11, 13, 0, 0, tzinfo=timezone.utc)
    ds = load_dataset(as_of=t_late, snapshot_dir=snap_dir, offline=True)
    assert ds.flares is None
    with pytest.raises(EndpointUnavailableError, match="FLR"):
        query_flares(as_of=t_late, snapshot_dir=snap_dir, offline=True)


def test_partial_snapshot_disallowed_failure_raises(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)
    sample = _sample_payloads()

    def handler(request: httpx.Request) -> httpx.Response:
        ep = request.url.path.rsplit("/", 1)[-1]
        if ep == "FLR":
            return httpx.Response(404)
        if ep == "IPS":
            return httpx.Response(500)
        return httpx.Response(200, json=sample[ep])

    client = DonkiClient(
        api_key="TEST",
        max_attempts=1,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(DonkiClientError):
        build_snapshot_from_api(
            start_date="2023-11-01",
            end_date="2023-11-30",
            out_dir=tmp_path / "snaps",
            raw_dir=tmp_path / "raw",
            client=client,
            allow_missing={"FLR"},
        )


def test_merge_endpoint_does_not_refetch_existing_raw(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)
    sample = _sample_payloads()
    raw_dir = tmp_path / "raw"
    snap_dir = tmp_path / "snaps"

    # Pre-populate CME, CMEAnalysis, IPS, GST, SEP in raw_dir
    for ep in ("CME", "CMEAnalysis", "IPS", "GST", "SEP"):
        save_raw_response(
            endpoint=ep,
            params={"startDate": "2023-11-01", "endDate": "2023-11-30"},
            payload=sample[ep],
            raw_dir=raw_dir,
        )

    fetched: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        ep = request.url.path.rsplit("/", 1)[-1]
        fetched.append(ep)
        return httpx.Response(200, json=sample[ep])

    client = DonkiClient(api_key="TEST", max_attempts=1, transport=httpx.MockTransport(handler))
    build_snapshot_from_api(
        start_date="2023-11-01",
        end_date="2023-11-30",
        out_dir=snap_dir,
        raw_dir=raw_dir,
        client=client,
        merge_endpoints={"FLR"},
    )
    assert set(fetched) == {"FLR"}
    ds = load_dataset(
        as_of=datetime(2023, 11, 13, 0, 0, tzinfo=timezone.utc),
        snapshot_dir=snap_dir,
        offline=True,
    )
    assert ds.flares is not None and len(ds.flares) == 1
    assert len(ds.cmes or []) == 1


def test_normalize_enlil_real_donki_keys_for_is_earth_associated():
    from core.ingestion.normalize import normalize_enlil

    # Real trimmed enlilList entry from 2023-11-01T13:25:00-CME-001 (non-Earth PSP glancing blow)
    non_earth = normalize_enlil(
        {
            "au": 2.0,
            "estimatedDuration": None,
            "estimatedShockArrivalTime": None,
            "impactList": [
                {
                    "arrivalTime": "2023-11-04T00:00Z",
                    "isGlancingBlow": True,
                    "isMinorImpact": False,
                    "location": "Parker Solar Probe",
                }
            ],
            "isEarthGB": False,
            "isEarthMinorImpact": False,
            "modelCompletionTime": "2023-11-02T12:00Z",
            "rmin_re": None,
        }
    )
    assert non_earth.is_earth_associated is False
    assert non_earth.is_earth_gb is False
    assert non_earth.is_earth_minor_impact is False

    earth_arrival = normalize_enlil(
        {
            "au": 2.0,
            "estimatedShockArrivalTime": "2023-11-25T17:01:00Z",
            "isEarthGB": False,
            "isEarthMinorImpact": False,
            "modelCompletionTime": "2023-11-23T16:14:00Z",
        }
    )
    assert earth_arrival.is_earth_associated is True


def test_from_raw_performs_zero_network_calls(monkeypatch, tmp_path: Path):
    sample = _sample_payloads()
    raw_dir = tmp_path / "raw"
    snap_dir = tmp_path / "snaps"
    for ep in ("CME", "CMEAnalysis", "IPS", "GST", "SEP"):
        save_raw_response(
            endpoint=ep,
            params={"startDate": "2023-11-01", "endDate": "2023-11-30"},
            payload=sample[ep],
            raw_dir=raw_dir,
        )

    def fail_network(*args, **kwargs):
        raise AssertionError("Network call attempted during --from-raw")

    monkeypatch.setattr(DonkiClient, "fetch", fail_network)
    monkeypatch.setattr(httpx.Client, "get", fail_network)

    rc = snapshot_main(
        ["--from-raw", "--raw-dir", str(raw_dir), "--out", str(snap_dir), "--allow-missing", "FLR"]
    )
    assert rc == 0
    raw_json = json.loads((snap_dir / "donki_snapshot.json").read_text(encoding="utf-8"))
    assert raw_json["flares"] is None
    assert raw_json["fetch_status"]["FLR"] == "unavailable_missing_raw"


def test_split_guard_blocks_test_and_holdout_unless_allowed(tmp_path: Path):
    snap_dir = tmp_path / "snapshots"
    build_snapshot_from_payloads(_sample_payloads(), out_dir=snap_dir)

    t_test = datetime(2024, 6, 1, 0, 0, tzinfo=timezone.utc)
    t_holdout = datetime(2025, 3, 1, 0, 0, tzinfo=timezone.utc)
    with pytest.raises(SplitGuardError):
        load_dataset(as_of=t_test, snapshot_dir=snap_dir, offline=True)
    with pytest.raises(SplitGuardError):
        load_dataset(as_of=t_holdout, snapshot_dir=snap_dir, offline=True)

    ds = load_dataset(as_of=t_test, snapshot_dir=snap_dir, offline=True, allow_non_train=True)
    assert len(ds.cmes or []) == 1


def test_snapshot_stops_cleanly_below_rate_limit_floor(monkeypatch, tmp_path: Path):
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)
    sample = _sample_payloads()

    def handler(request: httpx.Request) -> httpx.Response:
        ep = request.url.path.rsplit("/", 1)[-1]
        return httpx.Response(200, json=sample[ep], headers={"X-RateLimit-Remaining": "50"})

    client = DonkiClient(api_key="TEST", max_attempts=1, transport=httpx.MockTransport(handler))
    raw_dir = tmp_path / "raw"
    with pytest.raises(RateLimitBudgetStop, match="below floor"):
        build_snapshot_from_api(
            start_date="2023-11-01",
            end_date="2023-11-14",
            out_dir=tmp_path / "snaps",
            raw_dir=raw_dir,
            client=client,
            min_rate_limit_remaining=100,
        )
    # First chunk was saved before stopping
    assert len(load_raw_envelopes(raw_dir, endpoint="CME")) == 1
