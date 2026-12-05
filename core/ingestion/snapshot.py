"""Deterministic offline snapshot builder for DONKI data. OWNER: Person A.

Usage:
    python -m core.ingestion.snapshot --start 2023-11-01 --end 2023-11-30 --out data/snapshots/
    python -m core.ingestion.snapshot --from-raw data/raw/ --out data/snapshots/
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from core.ingestion.donki import DONKI_ENDPOINTS, DonkiClient
from core.ingestion.loader import SNAPSHOT_FILENAME
from core.ingestion.normalize import NormalizedDataset, normalize_payloads
from core.ingestion.raw_store import DEFAULT_RAW_DIR, load_raw_envelopes, save_raw_response


def build_snapshot_from_payloads(
    by_endpoint: dict[str, list[dict[str, Any]]],
    out_dir: Path,
) -> Path:
    """Normalize payloads and write a deterministic, fetch-timestamp-free snapshot with LF endings."""
    dataset: NormalizedDataset = normalize_payloads(by_endpoint)
    out_dir.mkdir(parents=True, exist_ok=True)
    out_path = out_dir / SNAPSHOT_FILENAME
    raw_obj = json.loads(dataset.model_dump_json())
    serialized = json.dumps(raw_obj, indent=2, sort_keys=True) + "\n"
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(serialized)
    return out_path


def build_snapshot_from_raw(raw_dir: Path, out_dir: Path) -> Path:
    """Build a deterministic snapshot from previously saved raw envelopes in ``raw_dir``."""
    by_endpoint: dict[str, list[dict[str, Any]]] = {ep: [] for ep in DONKI_ENDPOINTS}
    for env in load_raw_envelopes(raw_dir=raw_dir):
        ep = env.get("endpoint")
        payload = env.get("payload")
        if ep in by_endpoint and isinstance(payload, list):
            by_endpoint[ep].extend(payload)
    return build_snapshot_from_payloads(by_endpoint, out_dir=out_dir)


def build_snapshot_from_api(
    start_date: str,
    end_date: str,
    out_dir: Path,
    raw_dir: Path = DEFAULT_RAW_DIR,
    client: DonkiClient | None = None,
) -> Path:
    """Fetch all DONKI endpoints, save raw payloads immutably, and write the offline snapshot."""
    api = client or DonkiClient()
    by_endpoint: dict[str, list[dict[str, Any]]] = {}
    for ep in DONKI_ENDPOINTS:
        payload = api.fetch(ep, start_date=start_date, end_date=end_date)
        save_raw_response(
            endpoint=ep,
            params={"startDate": start_date, "endDate": end_date},
            payload=payload,
            raw_dir=raw_dir,
        )
        by_endpoint[ep] = payload
    return build_snapshot_from_payloads(by_endpoint, out_dir=out_dir)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build deterministic offline DONKI snapshot.")
    parser.add_argument("--start", help="Start date YYYY-MM-DD (required unless --from-raw is set)")
    parser.add_argument("--end", help="End date YYYY-MM-DD (required unless --from-raw is set)")
    parser.add_argument("--out", default="data/snapshots", help="Output snapshot directory")
    parser.add_argument("--raw-dir", default="data/raw", help="Raw storage directory")
    parser.add_argument("--from-raw", action="store_true", help="Build snapshot from --raw-dir without network")
    args = parser.parse_args(argv)

    out_dir = Path(args.out)
    raw_dir = Path(args.raw_dir)
    if args.from_raw:
        out_path = build_snapshot_from_raw(raw_dir=raw_dir, out_dir=out_dir)
    else:
        if not args.start or not args.end:
            parser.error("--start and --end are required unless --from-raw is specified.")
        out_path = build_snapshot_from_api(
            start_date=args.start, end_date=args.end, out_dir=out_dir, raw_dir=raw_dir
        )
    print(f"Wrote {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
