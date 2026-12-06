"""One-time script to fetch JPL Horizons heliocentric positions for STEREO-A (-234). OWNER: Person A."""
from __future__ import annotations

import argparse
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import httpx

HORIZONS_API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"


def _parse_vectors(text: str) -> list[dict[str, object]]:
    m = re.search(r"\$\$SOE\s*(.*?)\s*\$\$EOE", text, re.DOTALL)
    if not m:
        raise ValueError("Could not find $$SOE..$$EOE block in Horizons vector response.")
    rows: list[dict[str, object]] = []
    for raw_line in m.group(1).strip().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        # CSV VECTORS: JDTDB, Calendar Date (TDB), X, Y, Z, ...
        parts = [p.strip() for p in line.split(",")]
        date_str = parts[1].replace("A.D.", "").strip()
        for fmt in ("%Y-%b-%d %H:%M:%S.%f", "%Y-%b-%d %H:%M:%S", "%Y-%b-%d %H:%M"):
            try:
                dt = datetime.strptime(date_str, fmt).replace(tzinfo=timezone.utc)
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"Unrecognized Horizons vector date: {date_str!r}")
        rows.append(
            {
                "timestamp_utc": dt.isoformat().replace("+00:00", "Z"),
                "x_au": float(parts[2]),
                "y_au": float(parts[3]),
                "z_au": float(parts[4]),
            }
        )
    return rows


def fetch_stereoa_positions(
    start: str = "2023-11-01",
    end: str = "2023-12-01",
    step: str = "6h",
    out_path: Path = Path("tests/physics/fixtures/stereoa_nov2023.json"),
) -> Path:
    params = {
        "format": "json",
        "COMMAND": "'-234'",  # STEREO-A
        "OBJ_DATA": "'NO'",
        "MAKE_EPHEM": "'YES'",
        "EPHEM_TYPE": "'VECTORS'",
        "CENTER": "'500@10'",  # Heliocentric Sun
        "START_TIME": f"'{start}'",
        "STOP_TIME": f"'{end}'",
        "STEP_SIZE": f"'{step}'",
        "OUT_UNITS": "'AU-D'",
        "REF_PLANE": "'FRAME'",  # ICRF / J2000 equatorial (matches Skyfield ICRF)
        "VEC_TABLE": "'1'",  # Position (X, Y, Z) only
        "CSV_FORMAT": "'YES'",
    }
    resp = httpx.get(HORIZONS_API_URL, params=params, timeout=30.0)
    resp.raise_for_status()
    result_text = resp.json().get("result", "")
    rows = _parse_vectors(result_text)

    out_obj = {
        "source_url": HORIZONS_API_URL,
        "query_params": params,
        "frame": "ICRF/J2000 heliocentric (AU)",
        "target": "STEREO-A (-234)",
        "records": rows,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(out_obj, indent=2, sort_keys=True) + "\n")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch JPL Horizons STEREO-A heliocentric vectors.")
    parser.add_argument("--start", default="2023-11-01")
    parser.add_argument("--end", default="2023-12-01")
    parser.add_argument("--step", default="6h")
    parser.add_argument("--out", default="tests/physics/fixtures/stereoa_nov2023.json")
    args = parser.parse_args()
    out = fetch_stereoa_positions(args.start, args.end, args.step, Path(args.out))
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
