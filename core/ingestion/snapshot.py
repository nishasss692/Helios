"""Deterministic offline snapshot builder for DONKI data. OWNER: Person A.

Usage:
    python -m core.ingestion.snapshot --start 2023-11-01 --end 2023-11-30 --out data/snapshots/
    python -m core.ingestion.snapshot --from-raw --allow-missing FLR --out data/snapshots/
    python -m core.ingestion.snapshot --start 2023-11-01 --end 2023-11-30 --merge-endpoint FLR --out data/snapshots/
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Iterable
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

from core.ingestion.donki import (
    DONKI_ENDPOINTS,
    DonkiClient,
    DonkiClientError,
    _iter_date_chunks,
    _record_dedupe_key,
)
from core.ingestion.loader import SNAPSHOT_FILENAME
from core.ingestion.normalize import NormalizedDataset, normalize_payloads
from core.ingestion.raw_store import DEFAULT_RAW_DIR, load_raw_envelopes, save_raw_response


class RateLimitBudgetStop(RuntimeError):
    """Raised when X-RateLimit-Remaining drops below the configured safety floor."""


def _parse_endpoint_list(raw: str | None) -> set[str]:
    if not raw:
        return set()
    eps = {item.strip() for item in raw.split(",") if item.strip()}
    invalid = eps - set(DONKI_ENDPOINTS)
    if invalid:
        raise ValueError(f"Unknown DONKI endpoint(s): {sorted(invalid)}. Expected subset of {DONKI_ENDPOINTS}.")
    return eps


def _failure_status(exc: DonkiClientError) -> str:
    if exc.status_code is not None:
        return f"unavailable_http_{exc.status_code}"
    if exc.is_timeout:
        return "unavailable_timeout"
    return "unavailable_error"


def _existing_raw_for_range(
    raw_dir: Path,
    endpoint: str,
    start_date: str,
    end_date: str,
) -> list[dict[str, Any]] | None:
    envelopes = load_raw_envelopes(raw_dir=raw_dir, endpoint=endpoint)
    matched: list[dict[str, Any]] = []
    found = False
    for env in envelopes:
        params = env.get("params") or {}
        if params.get("startDate") == start_date and params.get("endDate") == end_date:
            payload = env.get("payload")
            if isinstance(payload, list):
                found = True
                matched.extend(payload)
    return matched if found else None


def _check_rate_limit_floor(client: DonkiClient, min_remaining: int) -> None:
    rem_str = client.last_rate_limit_remaining
    if rem_str is None:
        return
    try:
        rem = int(rem_str)
    except ValueError:
        return
    if rem < min_remaining:
        raise RateLimitBudgetStop(
            f"Stopping cleanly: X-RateLimit-Remaining={rem} dropped below floor ({min_remaining}). "
            "Completed chunks are saved in data/raw/ for resume."
        )


def build_snapshot_from_payloads(
    by_endpoint: dict[str, list[dict[str, Any]] | None],
    out_dir: Path,
    fetch_status: dict[str, str] | None = None,
) -> Path:
    """Normalize payloads and write a deterministic, fetch-timestamp-free snapshot with LF endings."""
    dataset: NormalizedDataset = normalize_payloads(by_endpoint, fetch_status=fetch_status)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / SNAPSHOT_FILENAME
    raw_obj = json.loads(dataset.model_dump_json())
    serialized = json.dumps(raw_obj, indent=2, sort_keys=True) + "\n"
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(serialized)
    return out_path


def build_snapshot_from_raw(
    raw_dir: Path,
    out_dir: Path,
    allow_missing: Iterable[str] = (),
    status_overrides: dict[str, str] | None = None,
) -> Path:
    """Build a deterministic snapshot from previously saved raw envelopes in ``raw_dir`` (no network)."""
    allowed = set(allow_missing)
    overrides = dict(status_overrides or {})
    envelopes = load_raw_envelopes(raw_dir=raw_dir)

    seen_endpoints: set[str] = set()
    by_endpoint: dict[str, list[dict[str, Any]] | None] = {ep: [] for ep in DONKI_ENDPOINTS}
    for env in envelopes:
        ep = env.get("endpoint")
        payload = env.get("payload")
        if ep in by_endpoint and isinstance(payload, list):
            seen_endpoints.add(ep)
            ep_list = by_endpoint[ep]
            if ep_list is not None:
                ep_list.extend(payload)

    fetch_status: dict[str, str] = {}
    for ep in DONKI_ENDPOINTS:
        if ep in seen_endpoints:
            fetch_status[ep] = "ok"
        elif ep in allowed:
            by_endpoint[ep] = None
            fetch_status[ep] = overrides.get(ep, "unavailable_missing_raw")
        else:
            raise FileNotFoundError(
                f"No raw payloads found for {ep} in {raw_dir}. Pass --allow-missing {ep} to allow partial snapshot."
            )

    return build_snapshot_from_payloads(by_endpoint, out_dir=out_dir, fetch_status=fetch_status)


def build_snapshot_from_api(
    start_date: str,
    end_date: str,
    out_dir: Path,
    raw_dir: Path = DEFAULT_RAW_DIR,
    client: DonkiClient | None = None,
    allow_missing: Iterable[str] = (),
    merge_endpoints: Iterable[str] = (),
    reuse_raw: bool = True,
    verbose: bool = False,
    min_rate_limit_remaining: int = 100,
) -> Path:
    """Fetch DONKI endpoints in 7-day chunks, save raw payloads immutably, and write snapshot."""
    api = client or DonkiClient(verbose=verbose)
    allowed = set(allow_missing)
    merge_set = set(merge_endpoints)
    to_fetch = list(merge_endpoints) if merge_endpoints else list(DONKI_ENDPOINTS)
    chunks = _iter_date_chunks(start_date, end_date, chunk_days=api.chunk_days)

    status_overrides: dict[str, str] = {}
    by_endpoint: dict[str, list[dict[str, Any]] | None] = {}
    for ep in to_fetch:
        if reuse_raw and ep not in merge_set:
            cached = _existing_raw_for_range(raw_dir, ep, start_date, end_date)
            if cached is not None:
                if verbose:
                    print(f"[snapshot] {ep}: reusing existing data/raw/ ({len(cached)} records)", file=sys.stderr)
                by_endpoint[ep] = cached
                status_overrides[ep] = "ok"
                continue

        combined: list[dict[str, Any]] = []
        seen_keys: set[Any] = set()
        failed_status: str | None = None

        for c_start, c_end in chunks:
            if reuse_raw and ep not in merge_set:
                chunk_cached = _existing_raw_for_range(raw_dir, ep, c_start, c_end)
                if chunk_cached is not None:
                    if verbose:
                        print(f"[snapshot] {ep} {c_start}..{c_end}: reusing raw", file=sys.stderr)
                    for rec in chunk_cached:
                        k = _record_dedupe_key(ep, rec)
                        if k not in seen_keys:
                            seen_keys.add(k)
                            combined.append(rec)
                    continue

            _check_rate_limit_floor(api, min_rate_limit_remaining)
            try:
                chunk_payload = api.fetch(ep, start_date=c_start, end_date=c_end)
            except DonkiClientError as exc:
                if ep not in allowed:
                    raise
                failed_status = _failure_status(exc)
                print(
                    f"WARNING: {ep} unavailable ({failed_status}); continuing per --allow-missing",
                    file=sys.stderr,
                )
                break

            save_raw_response(
                endpoint=ep,
                params={"startDate": c_start, "endDate": c_end},
                payload=chunk_payload,
                raw_dir=raw_dir,
            )
            for rec in chunk_payload:
                k = _record_dedupe_key(ep, rec)
                if k not in seen_keys:
                    seen_keys.add(k)
                    combined.append(rec)
            _check_rate_limit_floor(api, min_rate_limit_remaining)

        if failed_status is not None:
            status_overrides[ep] = failed_status
            by_endpoint[ep] = None
        else:
            status_overrides[ep] = "ok"
            by_endpoint[ep] = combined

    if merge_endpoints:
        return build_snapshot_from_raw(
            raw_dir=raw_dir,
            out_dir=out_dir,
            allow_missing=allowed,
            status_overrides=status_overrides,
        )

    return build_snapshot_from_payloads(by_endpoint, out_dir=out_dir, fetch_status=status_overrides)


def main(argv: list[str] | None = None) -> int:
    load_dotenv()
    parser = argparse.ArgumentParser(description="Build deterministic offline DONKI snapshot.")
    parser.add_argument("--start", help="Start date YYYY-MM-DD (required unless --from-raw is set)")
    parser.add_argument("--end", help="End date YYYY-MM-DD (required unless --from-raw is set)")
    parser.add_argument("--out", default="data/snapshots", help="Output snapshot directory")
    parser.add_argument("--raw-dir", default="data/raw", help="Raw storage directory")
    parser.add_argument("--from-raw", action="store_true", help="Build snapshot from --raw-dir without network")
    parser.add_argument(
        "--allow-missing",
        default="",
        help="Comma-separated DONKI endpoints allowed to fail or be absent (e.g. FLR)",
    )
    parser.add_argument(
        "--merge-endpoint",
        default="",
        help="Comma-separated DONKI endpoints to fetch and merge into existing --raw-dir",
    )
    parser.add_argument("--no-reuse-raw", action="store_true", help="Force API fetch even if raw exists")
    parser.add_argument("--min-rate-limit", type=int, default=100, help="Stop if X-RateLimit-Remaining < N")
    parser.add_argument("--verbose", action="store_true", help="Print per-request timing and rate-limit logs")
    args = parser.parse_args(argv)

    t0 = time.perf_counter()
    out_dir = Path(args.out)
    raw_dir = Path(args.raw_dir)
    allow_missing = _parse_endpoint_list(args.allow_missing)
    merge_endpoints = _parse_endpoint_list(args.merge_endpoint)

    if args.from_raw:
        out_path = build_snapshot_from_raw(
            raw_dir=raw_dir, out_dir=out_dir, allow_missing=allow_missing
        )
        print(f"Wrote {out_path} in {time.perf_counter() - t0:.2f}s (offline --from-raw)")
        return 0

    if not args.start or not args.end:
        parser.error("--start and --end are required unless --from-raw is specified.")

    client = DonkiClient(verbose=args.verbose)
    print(f"DONKI API key type: {client.key_type}")
    try:
        out_path = build_snapshot_from_api(
            start_date=args.start,
            end_date=args.end,
            out_dir=out_dir,
            raw_dir=raw_dir,
            client=client,
            allow_missing=allow_missing,
            merge_endpoints=merge_endpoints,
            reuse_raw=not args.no_reuse_raw,
            verbose=args.verbose,
            min_rate_limit_remaining=args.min_rate_limit,
        )
    except RateLimitBudgetStop as exc:
        print(str(exc), file=sys.stderr)
        return 2

    elapsed = time.perf_counter() - t0
    print(
        f"Wrote {out_path} in {elapsed:.2f}s "
        f"(key={client.key_type}, X-RateLimit-Remaining={client.last_rate_limit_remaining})"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
