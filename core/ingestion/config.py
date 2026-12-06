"""Ingestion configuration and heuristic publication lags (see docs/ASSUMPTIONS.md). OWNER: Person A."""
from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta


@dataclass(frozen=True)
class PublicationLagConfig:
    """Conservative fallback publication lags when DONKI ``submissionTime`` is absent.

    Set to the 2022-2023 TRAIN-split empirical p90 reporting lags (documented in
    ``docs/ASSUMPTIONS.md``). These fallbacks never fired on the 2022-2024 DONKI
    dataset because ``submissionTime`` was present on 100% of records.
    """

    cme_lag_s: int = round(25.43 * 3600)          # 25.43 h
    cme_analysis_lag_s: int = round(19.03 * 3600)  # 19.03 h
    ips_lag_s: int = round(301.23 * 3600)          # 301.23 h
    flr_lag_s: int = 3600                          # 1.00 h (FLR 404 in 2022-2024)
    gst_lag_s: int = round(59.84 * 3600)           # 59.84 h
    sep_lag_s: int = round(51.00 * 3600)           # 51.00 h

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
