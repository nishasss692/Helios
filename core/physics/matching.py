"""One-to-one CME <-> IPS shock matching with ambiguous multi-CME exclusion. OWNER: Person A.

Matching rule:
1. A shock (``IPS``) and ``CME`` are linked when ``cme.activity_id in ips.linked_events``
   or ``ips.activity_id in cme.linked_events``.
2. Ambiguous multi-CME shocks (an ``IPS`` linked to > 1 ``CME``) are flagged in
   ``MatchReport.ambiguous_shocks`` and excluded from ``MatchReport.matches`` so
   evaluation metrics never double-count or misattribute merged/interacting CMEs.
3. If > 1 single-CME shocks at the same normalized ``location`` link to the same ``CME``,
   those shocks are also flagged as ambiguous and excluded from ``matches``.
"""
from __future__ import annotations

from dataclasses import dataclass

from core.ingestion.normalize import CME, IPS


@dataclass(frozen=True)
class MatchedShock:
    cme_id: str
    ips_id: str
    location: str
    cme: CME
    ips: IPS


@dataclass(frozen=True)
class AmbiguousShock:
    ips_id: str
    location: str
    linked_cme_ids: tuple[str, ...]
    reason: str
    ips: IPS


@dataclass(frozen=True)
class MatchReport:
    matches: list[MatchedShock]
    ambiguous_shocks: list[AmbiguousShock]
    unmatched_shocks: list[IPS]


def match_cmes_and_shocks(cmes: list[CME], shocks: list[IPS]) -> MatchReport:
    """Perform clean one-to-one CME <-> IPS matching per observer location."""
    cme_by_id = {c.activity_id: c for c in cmes}

    # First pass: collect linked CME IDs per shock, flagging multi-CME shocks.
    single_cme_shocks: list[tuple[str, IPS]] = []
    ambiguous: list[AmbiguousShock] = []
    unmatched: list[IPS] = []

    for ips in shocks:
        loc = (ips.location or "").strip() or "unknown"
        linked_cids = sorted(
            {cid for cid in ips.linked_events if cid in cme_by_id}
            | {c.activity_id for c in cmes if ips.activity_id in c.linked_events}
        )
        if not linked_cids:
            unmatched.append(ips)
        elif len(linked_cids) > 1:
            ambiguous.append(
                AmbiguousShock(
                    ips_id=ips.activity_id,
                    location=loc,
                    linked_cme_ids=tuple(linked_cids),
                    reason="multi_cme_link",
                    ips=ips,
                )
            )
        else:
            single_cme_shocks.append((linked_cids[0], ips))

    # Second pass: enforce one-to-one per (cme_id, normalized location).
    by_cme_loc: dict[tuple[str, str], list[IPS]] = {}
    for cid, ips in single_cme_shocks:
        loc_key = (ips.location or "").strip().lower() or "unknown"
        by_cme_loc.setdefault((cid, loc_key), []).append(ips)

    matches: list[MatchedShock] = []
    for (cid, _loc_key), group in sorted(by_cme_loc.items()):
        if len(group) > 1:
            for ips in group:
                ambiguous.append(
                    AmbiguousShock(
                        ips_id=ips.activity_id,
                        location=(ips.location or "").strip() or "unknown",
                        linked_cme_ids=(cid,),
                        reason="duplicate_cme_location_shock",
                        ips=ips,
                    )
                )
        else:
            ips = group[0]
            matches.append(
                MatchedShock(
                    cme_id=cid,
                    ips_id=ips.activity_id,
                    location=(ips.location or "").strip() or "unknown",
                    cme=cme_by_id[cid],
                    ips=ips,
                )
            )

    return MatchReport(matches=matches, ambiguous_shocks=ambiguous, unmatched_shocks=unmatched)
