"""Build-time guard: fail if any non-(train|day1) snapshot or 2024 data is packaged."""
from __future__ import annotations

import json
import sys
from pathlib import Path

ALLOWED_SNAPSHOT_DIRS = {"train", "day1"}


def check_packaged_snapshots(snapshots_root: Path) -> None:
    """Verify only ``train`` and ``day1`` snapshots exist and contain no 2024 records."""
    if not snapshots_root.exists():
        return
    for child in snapshots_root.iterdir():
        if child.is_dir() and child.name not in ALLOWED_SNAPSHOT_DIRS:
            raise RuntimeError(
                f"Disallowed snapshot directory in build context: {child}. "
                f"Only {sorted(ALLOWED_SNAPSHOT_DIRS)} may be packaged."
            )
        if child.is_dir():
            snap_file = child / "donki_snapshot.json"
            if snap_file.exists():
                data = json.loads(snap_file.read_text(encoding="utf-8"))
                for key, ts_field in (
                    ("cmes", "start_time"),
                    ("cme_analyses", "submission_time"),
                    ("ips", "event_time"),
                ):
                    for rec in data.get(key) or []:
                        val = str(rec.get(ts_field) or "")
                        if val.startswith("2024"):
                            raise RuntimeError(f"2024 record detected in {snap_file} ({key}.{ts_field}={val}).")
        elif "2024" in child.name:
            raise RuntimeError(f"Disallowed 2024 file in build context: {child}")


def main(argv: list[str] | None = None) -> int:
    root = Path(argv[1]) if argv and len(argv) > 1 else Path("data/snapshots")
    check_packaged_snapshots(root)
    print(f"OK: {root} contains only allowed snapshots with no 2024 data.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
