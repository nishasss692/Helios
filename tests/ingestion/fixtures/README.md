# Ingestion Test Fixtures

- `donki_sample.json` is a **SYNTHETIC format-only** fixture (`"_synthetic": true`) crafted to exercise DONKI schema normalization, explicit `None` handling, `enlilList` parsing, and `as_of` / publication-lag filtering in offline unit tests.
- It does **not** represent real historical space-weather events or benchmark data.
