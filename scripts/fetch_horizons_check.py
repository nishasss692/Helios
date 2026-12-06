"""One-time script to fetch JPL Horizons reference values for Nov 2023 Mars conjunction. OWNER: Person A.

Saves query parameters, source URL, and parsed SEP (Sun-Observer-Target / S-O-T) and
one-way light-time (minutes -> seconds) to ``tests/physics/fixtures/horizons_nov2023.json``.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

import httpx

HORIZONS_API_URL = "https://ssd.jpl.nasa.gov/api/horizons.api"
DEFAULT_TIMESTAMPS = [
    "2023-11-11 00:00",
    "2023-11-15 00:00",
    "2023-11-18 00:00",
    "2023-11-20 00:00",
    "2023-11-25 00:00",
]


def _parse_horizons_table(text: str) -> list[dict[str, object]]:
    from datetime import datetime, timezone

    lines = text.splitlines()
    header_idx = next((i for i, line in enumerate(lines) if "Date__(UT)__HR:MN" in line), None)
    if header_idx is None:
        raise ValueError("Could not find CSV header line in Horizons response.")
    headers = [h.strip() for h in lines[header_idx].split(",")]
    lt_idx = next((i for i, h in enumerate(headers) if "LT" in h), None)
    sot_idx = next((i for i, h in enumerate(headers) if "S-O-T" in h), None)
    if lt_idx is None or sot_idx is None:
        raise ValueError(f"Missing LT/S-O-T columns in Horizons header: {headers}")

    m = re.search(r"\$\$SOE\s*(.*?)\s*\$\$EOE", text, re.DOTALL)
    if not m:
        raise ValueError("Could not find $$SOE..$$EOE block in Horizons response.")
    rows: list[dict[str, object]] = []
    for raw_line in m.group(1).strip().splitlines():
        line = raw_line.strip()
        if not line:
            continue
        parts = [p.strip() for p in line.split(",")]
        date_ut = parts[0]
        for fmt in ("%Y-%b-%d %H:%M:%S.%f", "%Y-%b-%d %H:%M:%S", "%Y-%b-%d %H:%M"):
            try:
                dt = datetime.strptime(date_ut, fmt).replace(tzinfo=timezone.utc)
                break
            except ValueError:
                continue
        else:
            raise ValueError(f"Unrecognized Horizons date format: {date_ut!r}")
        sot_deg = float(parts[sot_idx])
        lt_min = float(parts[lt_idx])
        rows.append(
            {
                "timestamp_utc": dt.isoformat().replace("+00:00", "Z"),
                "sep_angle_deg": sot_deg,
                "light_time_s": lt_min * 60.0,
            }
        )
    return rows


def fetch_horizons_nov2023(
    out_path: Path = Path("tests/physics/fixtures/horizons_nov2023.json"),
    timestamps: list[str] = DEFAULT_TIMESTAMPS,
) -> Path:
    tlist_str = ",".join(f"'{t}'" for t in timestamps)
    params = {
        "format": "json",
        "COMMAND": "'499'",  # Mars body center
        "OBJ_DATA": "'NO'",
        "MAKE_EPHEM": "'YES'",
        "EPHEM_TYPE": "'OBSERVER'",
        "CENTER": "'500@399'",  # Geocentric Earth
        "TLIST": tlist_str,
        "QUANTITIES": "'21,23'",  # 21 = 1-way down-leg light time (min), 23 = Sun-Observer-Target angle
        "CSV_FORMAT": "'YES'",
    }
    resp = httpx.get(HORIZONS_API_URL, params=params, timeout=30.0)
    resp.raise_for_status()
    payload = resp.json()
    result_text = payload.get("result", "")
    rows = _parse_horizons_table(result_text)

    out_obj = {
        "source_url": HORIZONS_API_URL,
        "query_params": params,
        "notes": "Real JPL Horizons observer ephemeris for Mars (499) from Geocentric Earth (500@399).",
        "records": rows,
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(out_obj, indent=2, sort_keys=True) + "\n")
    return out_path


def main() -> int:
    parser = argparse.ArgumentParser(description="Fetch JPL Horizons Nov 2023 Mars reference points.")
    parser.add_argument("--out", default="tests/physics/fixtures/horizons_nov2023.json")
    args = parser.parse_args()
    out = fetch_horizons_nov2023(out_path=Path(args.out))
    print(f"Wrote {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
