"""Artifact (.npz) and frozen-config helpers for the HELIOS API. OWNER: Person B."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import numpy as np

from core.benchmarks.calibration import load_priors_config
from core.physics.ensemble import EnsembleConfig, ObserverTrack

DEFAULT_TRACK_PATH = Path("tests/physics/fixtures/stereoa_2022_2024.json")


def artifacts_dir() -> Path:
    d = Path(os.environ.get("HELIOS_ARTIFACTS_DIR", "data/cache/ensembles"))
    d.mkdir(parents=True, exist_ok=True)
    return d


def artifacts_bucket() -> str | None:
    b = os.environ.get("HELIOS_ARTIFACTS_BUCKET") or os.environ.get("HELIOS_S3_BUCKET")
    return b.strip() if b and b.strip() else None


def safe_stem(ensemble_id: str) -> str:
    return ensemble_id.replace(":", "-").replace("/", "_")


def save_npz_artifact(ensemble_id: str, local_path: Path) -> tuple[str, str | None]:
    """Ensure local_path exists and upload to S3 if HELIOS_ARTIFACTS_BUCKET is set."""
    bucket = artifacts_bucket()
    s3_uri: str | None = None
    if bucket:
        import boto3

        key = f"ensembles/{safe_stem(ensemble_id)}.npz"
        boto3.client("s3").upload_file(str(local_path), bucket, key)
        s3_uri = f"s3://{bucket}/{key}"
    return str(local_path), s3_uri


def load_npz_arrays(local_path: str | None, s3_uri: str | None, ensemble_id: str) -> dict[str, np.ndarray]:
    """Load ensemble arrays from local_path, downloading from S3 if needed."""
    if local_path and Path(local_path).exists():
        with np.load(local_path) as data:
            return {k: np.array(data[k]) for k in data.files}
    if s3_uri and s3_uri.startswith("s3://"):
        import boto3

        _, rest = s3_uri.split("s3://", 1)
        bucket, key = rest.split("/", 1)
        dest = artifacts_dir() / f"{safe_stem(ensemble_id)}.npz"
        boto3.client("s3").download_file(bucket, key, str(dest))
        with np.load(dest) as data:
            return {k: np.array(data[k]) for k in data.files}
    raise FileNotFoundError(f"Ensemble arrays for {ensemble_id} not found locally or in S3.")


def build_ensemble_config(priors_version: str = "priors-v1.1", out_dir: Path | None = None) -> tuple[EnsembleConfig, float]:
    """Load frozen priors config from config/ without duplicating config logic."""
    tracks: dict[str, ObserverTrack] = {}
    if DEFAULT_TRACK_PATH.exists():
        tracks["stereo a"] = ObserverTrack.from_horizons_json(DEFAULT_TRACK_PATH, name="STEREO A")

    target_dir = out_dir or artifacts_dir()
    if priors_version == "priors-v1.1":
        cfg, k_infl = load_priors_config(Path("config/dbm_priors_v1_1.json"))
    elif priors_version == "priors-v1":
        cfg, k_infl = load_priors_config(Path("config/dbm_priors_v1.json"))
    elif priors_version == "default":
        cfg, k_infl = EnsembleConfig(), 1.0
    else:
        raise ValueError(f"Unknown priors_version={priors_version!r}")

    return (
        EnsembleConfig(
            config_version=cfg.config_version,
            priors=cfg.priors,
            sigma_lon_deg=cfg.sigma_lon_deg,
            sigma_lat_deg=cfg.sigma_lat_deg,
            sigma_half_angle_deg=cfg.sigma_half_angle_deg,
            flank_margin_deg=cfg.flank_margin_deg,
            out_dir=target_dir,
            observer_tracks=tracks,
        ),
        k_infl,
    )


def resolve_target_body_name(target: str) -> str:
    t = target.strip().lower()
    for body in ("earth", "mars", "moon"):
        if body in t:
            return body
    return t


def plan_diff_summary(plan_a: dict[str, Any], plan_b: dict[str, Any]) -> dict[str, Any]:
    """Compute per-job diff of plan_a against plan_b."""
    a_assign = {a["job_id"]: a for a in plan_a.get("assignments", [])}
    b_assign = {a["job_id"]: a for a in plan_b.get("assignments", [])}
    a_inf = {i["job_id"]: i for i in plan_a.get("infeasible", [])}
    b_inf = {i["job_id"]: i for i in plan_b.get("infeasible", [])}

    a_all = set(a_assign) | set(a_inf)
    b_all = set(b_assign) | set(b_inf)

    added_jobs = sorted(a_all - b_all)
    removed_jobs = sorted(b_all - a_all)
    newly_infeasible = sorted(jid for jid in (set(a_inf) - set(b_inf)) if jid in b_assign)

    fields = ("action", "window_start", "window_end", "loss_prob", "risk_value")
    changed_jobs: list[dict[str, Any]] = []
    for jid in sorted(set(a_assign) & set(b_assign)):
        aa, bb = a_assign[jid], b_assign[jid]
        if any(aa.get(f) != bb.get(f) for f in fields):
            changed_jobs.append(
                {
                    "job_id": jid,
                    "before": {f: bb.get(f) for f in fields},
                    "after": {f: aa.get(f) for f in fields},
                }
            )

    return {
        "changed_jobs": changed_jobs,
        "added_jobs": added_jobs,
        "removed_jobs": removed_jobs,
        "newly_infeasible": newly_infeasible,
    }
