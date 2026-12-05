"""NASA DONKI API client with retry, exponential backoff, and rate-limit handling. OWNER: Person A."""
from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import Any

import httpx

DONKI_BASE_URL = "https://api.nasa.gov/DONKI"
DONKI_ENDPOINTS = ("CME", "CMEAnalysis", "IPS", "FLR", "GST", "SEP")
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


class DonkiClientError(RuntimeError):
    """Raised when a DONKI API request fails after retries or in offline mode."""


class DonkiClient:
    """HTTP client for the NASA DONKI API (`https://api.nasa.gov/DONKI/<endpoint>`)."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DONKI_BASE_URL,
        timeout_s: float = 30.0,
        max_retries: int = 4,
        backoff_base_s: float = 1.0,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        self.api_key = api_key or os.environ.get("NASA_API_KEY") or "DEMO_KEY"
        self.base_url = base_url.rstrip("/")
        self.timeout_s = timeout_s
        self.max_retries = max_retries
        self.backoff_base_s = backoff_base_s
        self._transport = transport
        self._sleep = sleep_fn

    def fetch(
        self,
        endpoint: str,
        start_date: str,
        end_date: str,
        extra_params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """Fetch raw JSON records for one DONKI endpoint in [start_date, end_date] (YYYY-MM-DD)."""
        if os.environ.get("HELIOS_OFFLINE") == "1":
            raise DonkiClientError("DONKI network fetch is disabled when HELIOS_OFFLINE=1.")
        if endpoint not in DONKI_ENDPOINTS:
            raise ValueError(f"Unsupported DONKI endpoint {endpoint!r}; expected one of {DONKI_ENDPOINTS}.")

        params: dict[str, Any] = {
            "startDate": start_date,
            "endDate": end_date,
            "api_key": self.api_key,
        }
        if extra_params:
            params.update(extra_params)

        url = f"{self.base_url}/{endpoint}"
        last_exc: Exception | None = None

        with httpx.Client(timeout=self.timeout_s, transport=self._transport) as client:
            for attempt in range(self.max_retries + 1):
                try:
                    resp = client.get(url, params=params)
                except (httpx.TransportError, httpx.TimeoutException) as exc:
                    last_exc = exc
                    if attempt < self.max_retries:
                        self._sleep(self.backoff_base_s * (2**attempt))
                        continue
                    raise DonkiClientError(f"DONKI {endpoint} request failed: {exc}") from exc

                if resp.status_code in _RETRYABLE_STATUS_CODES:
                    if attempt < self.max_retries:
                        self._sleep(self._retry_delay(resp, attempt))
                        continue
                    raise DonkiClientError(
                        f"DONKI {endpoint} returned HTTP {resp.status_code} after {self.max_retries} retries."
                    )

                if resp.status_code >= 400:
                    raise DonkiClientError(f"DONKI {endpoint} returned HTTP {resp.status_code}: {resp.text}")

                # Respect rate limit header if exhausted before subsequent calls.
                remaining = resp.headers.get("X-RateLimit-Remaining")
                if remaining is not None:
                    try:
                        if int(remaining) <= 0:
                            self._sleep(self._retry_delay(resp, attempt=0))
                    except ValueError:
                        pass

                data = resp.json()
                if data is None:
                    return []
                if not isinstance(data, list):
                    raise DonkiClientError(f"Expected list from DONKI {endpoint}, got {type(data).__name__}.")
                return data

        raise DonkiClientError(f"DONKI {endpoint} failed: {last_exc}")

    def _retry_delay(self, resp: httpx.Response, attempt: int) -> float:
        retry_after = resp.headers.get("Retry-After")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass
        return self.backoff_base_s * (2**attempt)
