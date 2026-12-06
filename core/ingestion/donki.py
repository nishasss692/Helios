"""NASA DONKI API client with retry, backoff, sleep budget, and 7-day chunking. OWNER: Person A."""
from __future__ import annotations

import json
import os
import sys
import time
from collections.abc import Callable
from datetime import date, timedelta
from typing import Any

import httpx
from dotenv import load_dotenv

DONKI_BASE_URL = "https://api.nasa.gov/DONKI"
DONKI_ENDPOINTS = ("CME", "CMEAnalysis", "IPS", "FLR", "GST", "SEP")
_RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}
DEFAULT_TIMEOUT = httpx.Timeout(30.0, connect=5.0, read=30.0)


class DonkiClientError(RuntimeError):
    """Raised when a DONKI API request fails after retries, budget exhaustion, or offline mode."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int | None = None,
        is_timeout: bool = False,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.is_timeout = is_timeout


def _iter_date_chunks(start_date: str, end_date: str, chunk_days: int = 7) -> list[tuple[str, str]]:
    start = date.fromisoformat(start_date)
    end = date.fromisoformat(end_date)
    if end < start:
        raise ValueError(f"end_date ({end_date}) must be >= start_date ({start_date}).")
    chunks: list[tuple[str, str]] = []
    cur = start
    while cur <= end:
        chunk_end = min(cur + timedelta(days=chunk_days - 1), end)
        chunks.append((cur.isoformat(), chunk_end.isoformat()))
        cur = chunk_end + timedelta(days=1)
    return chunks


def _record_dedupe_key(endpoint: str, rec: dict[str, Any]) -> Any:
    if endpoint in {"CME", "IPS"} and rec.get("activityID"):
        return ("id", rec["activityID"])
    if endpoint == "FLR" and rec.get("flrID"):
        return ("id", rec["flrID"])
    if endpoint == "GST" and rec.get("gstID"):
        return ("id", rec["gstID"])
    if endpoint == "SEP" and rec.get("sepID"):
        return ("id", rec["sepID"])
    if endpoint == "CMEAnalysis":
        return (
            "analysis",
            rec.get("associatedCMEID") or rec.get("activityID"),
            rec.get("submissionTime"),
            rec.get("time21_5"),
            rec.get("speed"),
            rec.get("halfAngle"),
            rec.get("latitude"),
            rec.get("longitude"),
            rec.get("type"),
        )
    return ("raw", json.dumps(rec, sort_keys=True))


class DonkiClient:
    """HTTP client for the NASA DONKI API (`https://api.nasa.gov/DONKI/<endpoint>`)."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str = DONKI_BASE_URL,
        timeout: httpx.Timeout | float = DEFAULT_TIMEOUT,
        max_attempts: int = 3,
        max_total_sleep_s: float = 60.0,
        backoff_base_s: float = 1.0,
        chunk_days: int = 7,
        verbose: bool = False,
        transport: httpx.BaseTransport | None = None,
        sleep_fn: Callable[[float], None] = time.sleep,
    ) -> None:
        load_dotenv()
        self.api_key = api_key or os.environ.get("NASA_API_KEY") or "DEMO_KEY"
        self.key_type = "DEMO_KEY" if self.api_key == "DEMO_KEY" else "registered key"
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.max_attempts = max(1, max_attempts)
        self.max_total_sleep_s = max_total_sleep_s
        self.backoff_base_s = backoff_base_s
        self.chunk_days = max(1, chunk_days)
        self.verbose = verbose
        self._transport = transport
        self._sleep = sleep_fn
        self.last_rate_limit_remaining: str | None = None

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

        chunks = _iter_date_chunks(start_date, end_date, chunk_days=self.chunk_days)
        combined: list[dict[str, Any]] = []
        seen: set[Any] = set()

        with httpx.Client(timeout=self.timeout, transport=self._transport) as client:
            for c_start, c_end in chunks:
                records = self._fetch_chunk(client, endpoint, c_start, c_end, extra_params=extra_params)
                for rec in records:
                    key = _record_dedupe_key(endpoint, rec)
                    if key not in seen:
                        seen.add(key)
                        combined.append(rec)
        return combined

    def _fetch_chunk(
        self,
        client: httpx.Client,
        endpoint: str,
        start_date: str,
        end_date: str,
        extra_params: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {
            "startDate": start_date,
            "endDate": end_date,
            "api_key": self.api_key,
        }
        if extra_params:
            params.update(extra_params)

        url = f"{self.base_url}/{endpoint}"
        slept_s = 0.0
        last_exc: Exception | None = None

        for attempt in range(self.max_attempts):
            t0 = time.perf_counter()
            try:
                resp = client.get(url, params=params)
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                elapsed = time.perf_counter() - t0
                last_exc = exc
                if self.verbose:
                    print(
                        f"[donki] {endpoint} {start_date}..{end_date} attempt={attempt + 1}/{self.max_attempts} "
                        f"error={type(exc).__name__} elapsed={elapsed:.2f}s",
                        file=sys.stderr,
                    )
                if attempt + 1 < self.max_attempts:
                    delay = self._retry_delay_backoff(attempt)
                    slept_s = self._sleep_with_budget(endpoint, delay, slept_s)
                    continue
                raise DonkiClientError(
                    f"DONKI {endpoint} request failed: {exc}",
                    is_timeout=isinstance(exc, httpx.TimeoutException),
                ) from exc

            elapsed = time.perf_counter() - t0
            remaining = resp.headers.get("X-RateLimit-Remaining")
            if remaining is not None:
                self.last_rate_limit_remaining = remaining

            if self.verbose:
                print(
                    f"[donki] {endpoint} {start_date}..{end_date} status={resp.status_code} "
                    f"elapsed={elapsed:.2f}s X-RateLimit-Remaining={remaining}",
                    file=sys.stderr,
                )

            if resp.status_code in _RETRYABLE_STATUS_CODES:
                delay = self._retry_delay(resp, attempt)
                if attempt + 1 < self.max_attempts:
                    slept_s = self._sleep_with_budget(
                        endpoint, delay, slept_s, status_code=resp.status_code
                    )
                    continue
                raise DonkiClientError(
                    f"DONKI {endpoint} returned HTTP {resp.status_code} after {self.max_attempts} attempts.",
                    status_code=resp.status_code,
                )

            if resp.status_code >= 400:
                raise DonkiClientError(
                    f"DONKI {endpoint} returned HTTP {resp.status_code}: {resp.text}",
                    status_code=resp.status_code,
                )

            data = resp.json()
            if data is None:
                return []
            if not isinstance(data, list):
                raise DonkiClientError(f"Expected list from DONKI {endpoint}, got {type(data).__name__}.")
            return data

        raise DonkiClientError(f"DONKI {endpoint} failed: {last_exc}")

    def _sleep_with_budget(
        self,
        endpoint: str,
        delay: float,
        slept_s: float,
        status_code: int | None = None,
    ) -> float:
        if slept_s + delay > self.max_total_sleep_s:
            raise DonkiClientError(
                f"DONKI {endpoint} retry delay ({delay:.1f}s) exceeds remaining sleep budget "
                f"({self.max_total_sleep_s - slept_s:.1f}s of {self.max_total_sleep_s:.1f}s); failing fast.",
                status_code=status_code,
            )
        if self.verbose:
            print(f"[donki] {endpoint} sleeping {delay:.2f}s", file=sys.stderr)
        self._sleep(delay)
        return slept_s + delay

    def _retry_delay_backoff(self, attempt: int) -> float:
        return self.backoff_base_s * (2**attempt)

    def _retry_delay(self, resp: httpx.Response, attempt: int) -> float:
        retry_after = resp.headers.get("Retry-After")
        if retry_after is not None:
            try:
                return max(0.0, float(retry_after))
            except ValueError:
                pass
        return self._retry_delay_backoff(attempt)
