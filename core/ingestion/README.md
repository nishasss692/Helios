# core/ingestion  (Person A)
DONKI + NOAA SWPC connectors, immutable raw storage, normalisation (explicit nulls), snapshot builder.
Rules: every raw payload stored with fetch time + params; multi-analysis publication history kept for `as_of`;
`python -m core.ingestion.snapshot --out data/snapshots/` must produce a fully offline dataset.
