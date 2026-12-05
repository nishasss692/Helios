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
        assert request.url.params["endDate"] == "2023-11-15"
        if calls["count"] == 1:
            return httpx.Response(429, headers={"Retry-After": "2"})
        if calls["count"] == 2:
            return httpx.Response(503)
        return httpx.Response(200, json=[{"activityID": "2023-11-09T12:00:00-CME-001"}])

    client = DonkiClient(
        max_retries=3,
        backoff_base_s=0.5,
        transport=httpx.MockTransport(handler),
        sleep_fn=sleeps.append,
    )
    out = client.fetch("CME", "2023-11-01", "2023-11-15")
    assert len(out) == 1
    assert calls["count"] == 3
    assert sleeps == [2.0, 1.0]


def test_donki_client_blocks_network_in_offline_mode(monkeypatch):
    monkeypatch.setenv("HELIOS_OFFLINE", "1")
    client = DonkiClient()
    with pytest.raises(DonkiClientError, match="HELIOS_OFFLINE=1"):
        client.fetch("CME", "2023-11-01", "2023-11-15")
