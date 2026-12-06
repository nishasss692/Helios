import httpx
import pytest

from core.ingestion.donki import DonkiClient, DonkiClientError


def test_donki_client_retries_on_rate_limit_and_uses_env_key(monkeypatch):
    monkeypatch.setenv("NASA_API_KEY", "TEST_KEY_123")
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)

    calls = {"count": 0}
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        assert request.url.params["api_key"] == "TEST_KEY_123"
        assert request.url.params["startDate"] == "2023-11-01"
        assert request.url.params["endDate"] == "2023-11-05"
        if calls["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        if calls["count"] == 2:
            return httpx.Response(503)
        return httpx.Response(200, json=[{"activityID": "2023-11-09T12:00:00-CME-001"}])

    client = DonkiClient(
        max_attempts=3,
        backoff_base_s=0.5,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    assert client.key_type == "registered key"
    out = client.fetch("CME", "2023-11-01", "2023-11-05")
    assert len(out) == 1
    assert calls["count"] == 3
    assert sleeps == [2.0, 1.0]


def test_donki_client_does_not_retry_404(monkeypatch):
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)
    calls = {"count": 0}

    def handler(request: httpx.Request) -> httpx.Response:
        calls["count"] += 1
        return httpx.Response(404, json={"status": 404})

    client = DonkiClient(
        api_key="TEST_KEY",
        max_attempts=3,
        transport=httpx.MockTransport(handler),
    )
    with pytest.raises(DonkiClientError) as exc_info:
        client.fetch("FLR", "2023-11-01", "2023-11-05")
    assert exc_info.value.status_code == 404
    assert calls["count"] == 1


def test_donki_client_fails_fast_when_sleep_exceeds_budget(monkeypatch):
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)
    sleeps: list[float] = []

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "300"})

    client = DonkiClient(
        api_key="DEMO_KEY",
        max_attempts=3,
        max_total_sleep_s=60.0,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    assert client.key_type == "DEMO_KEY"
    with pytest.raises(DonkiClientError, match="sleep budget"):
        client.fetch("GST", "2023-11-01", "2023-11-05")
    assert sleeps == []


def test_donki_client_chunks_7_days_and_dedupes(monkeypatch):
    monkeypatch.delenv("HELIOS_OFFLINE", raising=False)
    seen_ranges: list[tuple[str, str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        s = request.url.params["startDate"]
        e = request.url.params["endDate"]
        seen_ranges.append((s, e))
        return httpx.Response(
            200,
            json=[
                {"activityID": "2023-11-07T00:00:00-CME-001"},
                {"activityID": f"{s}T01:00:00-CME-002"},
            ],
        )

    client = DonkiClient(api_key="TEST_KEY", transport=httpx.MockTransport(handler))
    out = client.fetch("CME", "2023-11-01", "2023-11-15")
    assert seen_ranges == [
        ("2023-11-01", "2023-11-07"),
        ("2023-11-08", "2023-11-14"),
        ("2023-11-15", "2023-11-15"),
    ]
    # 2023-11-07T00:00:00-CME-001 appeared in all 3 chunks, deduped to 1 + 3 unique = 4
    assert len(out) == 4


def test_donki_client_blocks_network_in_offline_mode(monkeypatch):
    monkeypatch.setenv("HELIOS_OFFLINE", "1")
    client = DonkiClient()
    with pytest.raises(DonkiClientError, match="HELIOS_OFFLINE=1"):
        client.fetch("CME", "2023-11-01", "2023-11-15")
