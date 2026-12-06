"""Build the frozen offline Day-1 fixture from data/raw/ (no network). OWNER: Person A."""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

from core.ingestion.donki import DONKI_ENDPOINTS
from core.ingestion.normalize import NormalizedDataset, normalize_payloads
from core.ingestion.raw_store import DEFAULT_RAW_DIR, load_raw_envelopes

DAY1_CME_IDS = (
    "2023-11-15T06:36:00-CME-001",
    "2023-11-22T21:36:00-CME-001",
)
MARS_CONJUNCTION_SOURCE_URL = (
    "https://www.jpl.nasa.gov/news/nasas-mars-fleet-will-still-conduct-science-while-lying-low/"
)


def build_day1_fixture(
    raw_dir: Path = DEFAULT_RAW_DIR,
    out_path: Path = Path("data/snapshots/day1/day1_fixture.json"),
) -> Path:
    """Extract the 2 Day-1 CMEs, all their analyses/Enlil runs, and linked IPS shocks."""
    envelopes = load_raw_envelopes(raw_dir=raw_dir)
    by_endpoint: dict[str, list[dict[str, Any]] | None] = {ep: [] for ep in DONKI_ENDPOINTS}
    seen_eps: set[str] = set()
    for env in envelopes:
        ep = env.get("endpoint")
        payload = env.get("payload")
        if ep in by_endpoint and isinstance(payload, list):
            seen_eps.add(ep)
            ep_list = by_endpoint[ep]
            if ep_list is not None:
                ep_list.extend(payload)

    fetch_status: dict[str, str] = {}
    for ep in DONKI_ENDPOINTS:
        if ep in seen_eps:
            fetch_status[ep] = "ok"
        elif ep == "FLR":
            by_endpoint[ep] = None
            fetch_status[ep] = "unavailable_http_404"
        else:
            raise FileNotFoundError(f"Missing raw payloads for {ep} in {raw_dir}")

    full = normalize_payloads(by_endpoint, fetch_status=fetch_status)
    target_set = set(DAY1_CME_IDS)

    cmes = [c for c in (full.cmes or []) if c.activity_id in target_set]
    analyses = [a for a in (full.cme_analyses or []) if a.associated_cme_id in target_set]
    ips = [
        s
        for s in (full.ips or [])
        if any(cid in target_set for cid in s.linked_events)
        or any(s.activity_id in c.linked_events for c in cmes)
    ]

    basis_counts = Counter(
        r.as_of_basis for r in [*cmes, *analyses, *ips]
    )

    fixture = NormalizedDataset(
        cmes=cmes,
        cme_analyses=analyses,
        ips=ips,
        flares=None,
        storms=[],
        seps=[],
        fetch_status=fetch_status,
        metadata={
            "note": (
                "Real NASA DONKI records extracted offline from data/raw/ for the HELIOS Day-1 fixture "
                "(no synthetic or invented events)."
            ),
            "conjunction_window": {
                "body": "mars",
                "moratorium_start": "2023-11-11T00:00:00Z",
                "moratorium_end": "2023-11-25T23:59:59Z",
                "source_url": MARS_CONJUNCTION_SOURCE_URL,
            },
            "as_of_basis": {
                "submission_time": basis_counts.get("submission_time", 0),
                "fallback_lag": basis_counts.get("fallback_lag", 0),
            },
        },
    )

    out_path.parent.mkdir(parents=True, exist_ok=True)
    serialized = json.dumps(json.loads(fixture.model_dump_json()), indent=2, sort_keys=True) + "\n"
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(serialized)
    return out_path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build offline Day-1 fixture JSON.")
    parser.add_argument("--raw-dir", default="data/raw", help="Raw DONKI directory")
    parser.add_argument("--out", default="data/snapshots/day1/day1_fixture.json", help="Output fixture path")
    args = parser.parse_args(argv)
    out = build_day1_fixture(raw_dir=Path(args.raw_dir), out_path=Path(args.out))
    print(f"Wrote {out} ({out.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
