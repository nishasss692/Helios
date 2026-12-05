"""Immutable raw payload store under data/raw/ (gitignored). OWNER: Person A."""
from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

DEFAULT_RAW_DIR = Path("data/raw")


def save_raw_response(
    endpoint: str,
    params: dict[str, Any],
    payload: list[dict[str, Any]],
    raw_dir: Path = DEFAULT_RAW_DIR,
    fetched_at: datetime | None = None,
) -> Path:
    """Write a raw DONKI payload immutably with fetch timestamp and sanitized request params."""
    ts = (fetched_at or datetime.now(timezone.utc)).astimezone(timezone.utc)
    safe_params = {k: v for k, v in sorted(params.items()) if k != "api_key"}
    envelope = {
        "endpoint": endpoint,
        "fetched_at": ts.isoformat().replace("+00:00", "Z"),
        "params": safe_params,
        "payload": payload,
    }
    serialized = json.dumps(envelope, indent=2, sort_keys=True) + "\n"
    digest = hashlib.sha256(serialized.encode("utf-8")).hexdigest()[:12]
    start = str(safe_params.get("startDate", "unknown"))
    end = str(safe_params.get("endDate", "unknown"))
    ts_tag = ts.strftime("%Y%m%dT%H%M%SZ")

    target_dir = raw_dir / endpoint
    target_dir.mkdir(parents=True, exist_ok=True)
    path = target_dir / f"{start}_{end}_{ts_tag}_{digest}.json"

    # Write-once: never overwrite an existing raw capture.
    with path.open("x", encoding="utf-8", newline="\n") as f:
        f.write(serialized)
    return path


def load_raw_envelopes(
    raw_dir: Path = DEFAULT_RAW_DIR,
    endpoint: str | None = None,
) -> list[dict[str, Any]]:
    """Read stored raw envelopes from raw_dir in deterministic path order."""
    if not raw_dir.exists():
        return []
    search_root = raw_dir / endpoint if endpoint else raw_dir
    if not search_root.exists():
        return []
    files = sorted(p for p in search_root.rglob("*.json") if p.is_file())
    return [json.loads(p.read_text(encoding="utf-8")) for p in files]
