"""as_of-filtered query functions over snapshots or raw DONKI stores. OWNER: Person A.

Timestamp used for ``as_of`` filtering per record type (records without a known timestamp <= as_of
are excluded so later-published information never leaks):
- ``CME``: ``submission_time`` if present, otherwise ``start_time``
- ``CMEAnalysis``: ``submission_time`` if present, otherwise ``time21_5``
- ``IPS``: ``submission_time`` if present, otherwise ``event_time``
- ``FLR``: ``submission_time`` if present, otherwise ``begin_time``
- ``GST``: ``submission_time`` if present, otherwise ``start_time`` (plus ``all_kp_index`` filtered by ``observed_time <= as_of``)
- ``SEP``: ``submission_time`` if present, otherwise ``event_time``
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.ingestion.donki import DONKI_ENDPOINTS
from core.ingestion.normalize import (
    CME,
    FLR,
    GST,
    IPS,
    SEP,
    CMEAnalysis,
    NormalizedDataset,
    normalize_payloads,
)
from core.ingestion.raw_store import DEFAULT_RAW_DIR, load_raw_envelopes

DEFAULT_SNAPSHOT_DIR = Path("data/snapshots")
SNAPSHOT_FILENAME = "donki_snapshot.json"


def _require_utc(as_of: datetime) -> datetime:
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware (UTC). Naive datetimes are rejected.")
    return as_of.astimezone(timezone.utc)


def _is_offline(offline: bool | None) -> bool:
    if offline is not None:
        return offline
    return os.environ.get("HELIOS_OFFLINE") == "1"


def _load_unfiltered_dataset(
    snapshot_dir: Path = DEFAULT_SNAPSHOT_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    offline: bool | None = None,
) -> NormalizedDataset:
    snapshot_path = snapshot_dir / SNAPSHOT_FILENAME
    if _is_offline(offline) or snapshot_path.exists():
        if not snapshot_path.exists():
            raise FileNotFoundError(
                f"Offline snapshot not found at {snapshot_path}. Build it with `make snapshot`."
            )
        return NormalizedDataset.model_validate_json(snapshot_path.read_text(encoding="utf-8"))

    by_endpoint: dict[str, list[dict[str, Any]]] = {ep: [] for ep in DONKI_ENDPOINTS}
    for env in load_raw_envelopes(raw_dir=raw_dir):
        ep = env.get("endpoint")
        payload = env.get("payload")
        if ep in by_endpoint and isinstance(payload, list):
            by_endpoint[ep].extend(payload)
    return normalize_payloads(by_endpoint)


def load_dataset(
    as_of: datetime,
    snapshot_dir: Path = DEFAULT_SNAPSHOT_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    offline: bool | None = None,
) -> NormalizedDataset:
    """Load normalized DONKI records visible at or before ``as_of``."""
    cutoff = _require_utc(as_of)
    ds = _load_unfiltered_dataset(snapshot_dir=snapshot_dir, raw_dir=raw_dir, offline=offline)

    cmes = [c for c in ds.cmes if (c.submission_time or c.start_time) <= cutoff]
    analyses = [
        a
        for a in ds.cme_analyses
        if (ts := (a.submission_time or a.time21_5)) is not None and ts <= cutoff
    ]
    ips = [s for s in ds.ips if (s.submission_time or s.event_time) <= cutoff]
    flares = [f for f in ds.flares if (f.submission_time or f.begin_time) <= cutoff]
    storms = [
        g.model_copy(update={"all_kp_index": [k for k in g.all_kp_index if k.observed_time <= cutoff]})
        for g in ds.storms
        if (g.submission_time or g.start_time) <= cutoff
    ]
    seps = [p for p in ds.seps if (p.submission_time or p.event_time) <= cutoff]

    return NormalizedDataset(
        cmes=cmes,
        cme_analyses=analyses,
        ips=ips,
        flares=flares,
        storms=storms,
        seps=seps,
    )


def query_cmes(as_of: datetime, **kwargs: Any) -> list[CME]:
    return load_dataset(as_of=as_of, **kwargs).cmes


def query_cme_analyses(
    as_of: datetime,
    cme_id: str | None = None,
    **kwargs: Any,
) -> list[CMEAnalysis]:
    analyses = load_dataset(as_of=as_of, **kwargs).cme_analyses
    if cme_id is not None:
        return [a for a in analyses if a.associated_cme_id == cme_id]
    return analyses


def query_ips(as_of: datetime, **kwargs: Any) -> list[IPS]:
    return load_dataset(as_of=as_of, **kwargs).ips


def query_flares(as_of: datetime, **kwargs: Any) -> list[FLR]:
    return load_dataset(as_of=as_of, **kwargs).flares


def query_storms(as_of: datetime, **kwargs: Any) -> list[GST]:
    return load_dataset(as_of=as_of, **kwargs).storms


def query_seps(as_of: datetime, **kwargs: Any) -> list[SEP]:
    return load_dataset(as_of=as_of, **kwargs).seps
