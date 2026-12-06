"""as_of-filtered query functions over snapshots or raw DONKI stores. OWNER: Person A.

Timestamp used for ``as_of`` filtering per record type (records without a known timestamp <= as_of
are excluded so later-published information never leaks):
- ``CME``: ``submission_time`` if present, else ``start_time + lag_config.lag_for("CME")``
- ``CMEAnalysis``: ``submission_time`` if present, else ``time21_5 + lag_config.lag_for("CMEAnalysis")``
  (plus ``enlil_list`` filtered by ``model_completion_time <= as_of``)
- ``IPS``: ``submission_time`` if present, else ``event_time + lag_config.lag_for("IPS")``
- ``FLR``: ``submission_time`` if present, else ``begin_time + lag_config.lag_for("FLR")``
- ``GST``: ``submission_time`` if present, else ``start_time + lag_config.lag_for("GST")``
  (plus ``all_kp_index`` filtered by ``observed_time <= as_of``)
- ``SEP``: ``submission_time`` if present, else ``event_time + lag_config.lag_for("SEP")``
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.ingestion.config import PublicationLagConfig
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
DEFAULT_SPLITS_PATH = Path("config/splits.json")


class EndpointUnavailableError(RuntimeError):
    """Raised when querying an endpoint whose snapshot field is null/unavailable."""


class SplitGuardError(RuntimeError):
    """Raised when querying test/holdout dates without allow_non_train=True."""


def _train_cutoff(splits_path: Path = DEFAULT_SPLITS_PATH) -> datetime | None:
    if not splits_path.exists():
        return None
    splits = json.loads(splits_path.read_text(encoding="utf-8"))
    end_str = splits.get("train", {}).get("end")
    if not end_str:
        return None
    return datetime.fromisoformat(f"{end_str}T23:59:59+00:00").astimezone(timezone.utc)


def _require_utc(as_of: datetime) -> datetime:
    if as_of.tzinfo is None:
        raise ValueError("as_of must be timezone-aware (UTC). Naive datetimes are rejected.")
    return as_of.astimezone(timezone.utc)


def _is_offline(offline: bool | None) -> bool:
    if offline is not None:
        return offline
    return os.environ.get("HELIOS_OFFLINE") == "1"


def _effective_pub_time(
    submission_time: datetime | None,
    event_time: datetime | None,
    kind: str,
    lag_config: PublicationLagConfig,
) -> datetime | None:
    if submission_time is not None:
        return submission_time
    if event_time is None:
        return None
    return event_time + lag_config.lag_for(kind)


def _load_unfiltered_dataset(
    snapshot_dir: Path = DEFAULT_SNAPSHOT_DIR,
    raw_dir: Path = DEFAULT_RAW_DIR,
    offline: bool | None = None,
    snapshot_filename: str = SNAPSHOT_FILENAME,
) -> NormalizedDataset:
    snapshot_path = snapshot_dir / snapshot_filename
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
    lag_config: PublicationLagConfig | None = None,
    snapshot_filename: str = SNAPSHOT_FILENAME,
    allow_non_train: bool = False,
    splits_path: Path = DEFAULT_SPLITS_PATH,
) -> NormalizedDataset:
    """Load normalized DONKI records visible at or before ``as_of``."""
    cutoff = _require_utc(as_of)
    if not allow_non_train:
        train_end = _train_cutoff(splits_path)
        if train_end is not None and cutoff > train_end:
            raise SplitGuardError(
                f"as_of={cutoff.isoformat()} is after train split end ({train_end.isoformat()}); "
                "pass allow_non_train=True in benchmark evaluation only."
            )
    lags = lag_config or PublicationLagConfig()
    ds = _load_unfiltered_dataset(
        snapshot_dir=snapshot_dir,
        raw_dir=raw_dir,
        offline=offline,
        snapshot_filename=snapshot_filename,
    )

    cmes = (
        None
        if ds.cmes is None
        else [
            c
            for c in ds.cmes
            if (ts := _effective_pub_time(c.submission_time, c.start_time, "CME", lags)) is not None
            and ts <= cutoff
        ]
    )
    analyses = (
        None
        if ds.cme_analyses is None
        else [
            a.model_copy(
                update={
                    "enlil_list": [
                        e
                        for e in a.enlil_list
                        if e.model_completion_time is not None and e.model_completion_time <= cutoff
                    ]
                }
            )
            for a in ds.cme_analyses
            if (ts := _effective_pub_time(a.submission_time, a.time21_5, "CMEAnalysis", lags))
            is not None
            and ts <= cutoff
        ]
    )
    ips = (
        None
        if ds.ips is None
        else [
            s
            for s in ds.ips
            if (ts := _effective_pub_time(s.submission_time, s.event_time, "IPS", lags)) is not None
            and ts <= cutoff
        ]
    )
    flares = (
        None
        if ds.flares is None
        else [
            f
            for f in ds.flares
            if (ts := _effective_pub_time(f.submission_time, f.begin_time, "FLR", lags)) is not None
            and ts <= cutoff
        ]
    )
    storms = (
        None
        if ds.storms is None
        else [
            g.model_copy(update={"all_kp_index": [k for k in g.all_kp_index if k.observed_time <= cutoff]})
            for g in ds.storms
            if (ts := _effective_pub_time(g.submission_time, g.start_time, "GST", lags)) is not None
            and ts <= cutoff
        ]
    )
    seps = (
        None
        if ds.seps is None
        else [
            p
            for p in ds.seps
            if (ts := _effective_pub_time(p.submission_time, p.event_time, "SEP", lags)) is not None
            and ts <= cutoff
        ]
    )

    return NormalizedDataset(
        cmes=cmes,
        cme_analyses=analyses,
        ips=ips,
        flares=flares,
        storms=storms,
        seps=seps,
        fetch_status=ds.fetch_status,
        metadata=ds.metadata,
    )


def _require_available(value: Any, endpoint: str, fetch_status: dict[str, str]) -> Any:
    if value is None:
        status = fetch_status.get(endpoint, "unavailable")
        raise EndpointUnavailableError(f"DONKI endpoint {endpoint!r} is unavailable in snapshot (status={status}).")
    return value


def query_cmes(as_of: datetime, **kwargs: Any) -> list[CME]:
    ds = load_dataset(as_of=as_of, **kwargs)
    return _require_available(ds.cmes, "CME", ds.fetch_status)


def query_cme_analyses(
    as_of: datetime,
    cme_id: str | None = None,
    **kwargs: Any,
) -> list[CMEAnalysis]:
    ds = load_dataset(as_of=as_of, **kwargs)
    analyses = _require_available(ds.cme_analyses, "CMEAnalysis", ds.fetch_status)
    if cme_id is not None:
        return [a for a in analyses if a.associated_cme_id == cme_id]
    return analyses


def query_ips(as_of: datetime, **kwargs: Any) -> list[IPS]:
    ds = load_dataset(as_of=as_of, **kwargs)
    return _require_available(ds.ips, "IPS", ds.fetch_status)


def query_flares(as_of: datetime, **kwargs: Any) -> list[FLR]:
    ds = load_dataset(as_of=as_of, **kwargs)
    return _require_available(ds.flares, "FLR", ds.fetch_status)


def query_storms(as_of: datetime, **kwargs: Any) -> list[GST]:
    ds = load_dataset(as_of=as_of, **kwargs)
    return _require_available(ds.storms, "GST", ds.fetch_status)


def query_seps(as_of: datetime, **kwargs: Any) -> list[SEP]:
    ds = load_dataset(as_of=as_of, **kwargs)
    return _require_available(ds.seps, "SEP", ds.fetch_status)
