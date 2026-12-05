"""Ingestion configuration and heuristic publication lags (see docs/ASSUMPTIONS.md). OWNER: Person A."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class PublicationLagConfig:
    """Conservative fallback publication lags when DONKI ``submissionTime`` is absent.

    These are heuristic defaults (documented in ``docs/ASSUMPTIONS.md``) so ``as_of``
    queries never leak an event at its raw physical onset time before a report could
    have been published.
    """

    cme_lag_s: int = 4 * 3600
    cme_analysis_lag_s: int = 4 * 3600
    ips_lag_s: int = 2 * 3600
    flr_lag_s: int = 1 * 3600
    gst_lag_s: int = 3 * 3600
    sep_lag_s: int = 1 * 3600

    def lag_for(self, kind: str) -> timedelta:
        mapping = {
            "CME": self.cme_lag_s,
            "CMEAnalysis": self.cme_analysis_lag_s,
            "IPS": self.ips_lag_s,
            "FLR": self.flr_lag_s,
            "GST": self.gst_lag_s,
            "SEP": self.sep_lag_s,
        }
        if kind not in mapping:
            raise ValueError(f"Unknown DONKI record kind {kind!r}")
        return timedelta(seconds=mapping[kind])
