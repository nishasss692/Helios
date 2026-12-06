"""Offline Day-1 CME candidate finder from data/snapshots/donki_snapshot.json. OWNER: Person A.

Linking fields used (checked symmetrically):
- CME <-> CMEAnalysis: ``CMEAnalysis.associated_cme_id == CME.activity_id``
- CME <-> IPS shock: ``CME.activity_id in IPS.linked_events`` OR ``IPS.activity_id in CME.linked_events``
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from core.ingestion.normalize import CME, IPS, CMEAnalysis, NormalizedDataset


@dataclass(frozen=True)
class CandidateRow:
    cme_id: str
    cme_start_time: str
    analysis_submission_time: str
    speed: str
    half_angle: str
    longitude: str
    latitude: str
    enlil_estimated_arrival: str
    enlil_model_completion: str
    ips_event_time: str
    ips_location: str
    arrival_error_hours: str
    is_earth_associated: str


@dataclass(frozen=True)
class CandidateReport:
    rows: list[CandidateRow]
    cmes_with_enlil_no_shock: int
    shocks_with_no_cme: int
    ips_earth_count: int


def _fmt_dt(dt: datetime | None) -> str:
    if dt is None:
        return "null"
    return dt.isoformat().replace("+00:00", "Z")


def _fmt_num(val: float | None) -> str:
    return "null" if val is None else f"{val:g}"


def _fmt_bool(val: bool | None) -> str:
    return "null" if val is None else str(val).lower()


def find_day1_candidates(dataset: NormalizedDataset) -> CandidateReport:
    cmes: list[CME] = dataset.cmes or []
    analyses: list[CMEAnalysis] = dataset.cme_analyses or []
    shocks: list[IPS] = dataset.ips or []

    cme_by_id = {c.activity_id: c for c in cmes}
    analyses_by_cme: dict[str, list[CMEAnalysis]] = {}
    for a in analyses:
        if a.associated_cme_id:
            analyses_by_cme.setdefault(a.associated_cme_id, []).append(a)

    shocks_by_cme: dict[str, list[IPS]] = {}
    shocks_with_cme: set[str] = set()
    for ips in shocks:
        linked_cme_ids = {
            cid for cid in ips.linked_events if cid in cme_by_id
        } | {
            c.activity_id for c in cmes if ips.activity_id in c.linked_events
        }
        if linked_cme_ids:
            shocks_with_cme.add(ips.activity_id)
        for cid in sorted(linked_cme_ids):
            shocks_by_cme.setdefault(cid, []).append(ips)

    rows: list[CandidateRow] = []
    cmes_with_enlil_no_shock = 0

    for cme in cmes:
        cme_analyses = [a for a in analyses_by_cme.get(cme.activity_id, []) if a.enlil_list]
        if not cme_analyses:
            continue
        linked_shocks = shocks_by_cme.get(cme.activity_id, [])
        if not linked_shocks:
            cmes_with_enlil_no_shock += 1
            continue

        for analysis in cme_analyses:
            for enlil in analysis.enlil_list:
                for ips in linked_shocks:
                    if enlil.estimated_shock_arrival_time is not None:
                        err_h = (ips.event_time - enlil.estimated_shock_arrival_time).total_seconds() / 3600.0
                        err_str = f"{err_h:+.2f}"
                    else:
                        err_str = "null"
                    rows.append(
                        CandidateRow(
                            cme_id=cme.activity_id,
                            cme_start_time=_fmt_dt(cme.start_time),
                            analysis_submission_time=_fmt_dt(analysis.submission_time),
                            speed=_fmt_num(analysis.speed),
                            half_angle=_fmt_num(analysis.half_angle),
                            longitude=_fmt_num(analysis.longitude),
                            latitude=_fmt_num(analysis.latitude),
                            enlil_estimated_arrival=_fmt_dt(enlil.estimated_shock_arrival_time),
                            enlil_model_completion=_fmt_dt(enlil.model_completion_time),
                            ips_event_time=_fmt_dt(ips.event_time),
                            ips_location=ips.location or "null",
                            arrival_error_hours=err_str,
                            is_earth_associated=_fmt_bool(enlil.is_earth_associated),
                        )
                    )

    shocks_with_no_cme = sum(1 for s in shocks if s.activity_id not in shocks_with_cme)
    ips_earth_count = sum(1 for s in shocks if (s.location or "").strip().lower() == "earth")

    return CandidateReport(
        rows=rows,
        cmes_with_enlil_no_shock=cmes_with_enlil_no_shock,
        shocks_with_no_cme=shocks_with_no_cme,
        ips_earth_count=ips_earth_count,
    )


def format_markdown_report(report: CandidateReport) -> str:
    headers = [
        "cme_id",
        "cme_start_time",
        "analysis_submission_time",
        "speed",
        "half_angle",
        "longitude",
        "latitude",
        "enlil_estimated_shock_arrival_time",
        "enlil_model_completion_time",
        "ips_event_time",
        "ips_location",
        "arrival_error_h (obs-est)",
        "is_earth_associated",
    ]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(["---"] * len(headers)) + " |",
    ]
    for r in report.rows:
        lines.append(
            "| "
            + " | ".join(
                [
                    r.cme_id,
                    r.cme_start_time,
                    r.analysis_submission_time,
                    r.speed,
                    r.half_angle,
                    r.longitude,
                    r.latitude,
                    r.enlil_estimated_arrival,
                    r.enlil_model_completion,
                    r.ips_event_time,
                    r.ips_location,
                    r.arrival_error_hours,
                    r.is_earth_associated,
                ]
            )
            + " |"
        )
    lines.append("")
    lines.append(f"- CMEs with enlil_list but no linked shock: {report.cmes_with_enlil_no_shock}")
    lines.append(f"- IPS shocks with no linked CME: {report.shocks_with_no_cme}")
    lines.append(f"- IPS records with location == Earth: {report.ips_earth_count}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Print Day-1 CME candidate table from offline snapshot.")
    parser.add_argument("--snapshot", default="data/snapshots/donki_snapshot.json", help="Path to snapshot JSON")
    args = parser.parse_args(argv)

    dataset = NormalizedDataset.model_validate_json(Path(args.snapshot).read_text(encoding="utf-8"))
    report = find_day1_candidates(dataset)
    print(format_markdown_report(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
