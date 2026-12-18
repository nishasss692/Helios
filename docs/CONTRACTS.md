# Shared contracts (v0.1.0, DRAFT: both people review, then freeze)

Source of truth: `core/contracts/*.py` (Pydantic v2, `extra="forbid"`, UTC-aware datetimes only).

| Contract | Producer -> Consumer | File |
|---|---|---|
| `GeometrySeries` | A -> B (API, 3D UI) | `geometry.py` |
| `EnsembleSummary` | A -> B (Forecaster, 3D UI) | `ensemble.py` |
| `RiskSeries` | A -> B (Planner, Timeline) | `risk.py` |
| `JobQueueConstraints` | B -> A (scheduler) | `jobs.py` |
| `SchedulePlan` | A -> B (Verifier, UI) | `plan.py` |

## Deliberate deviations from docs/WORK_DIVISION.md (decide together, then delete this section)
- `station_visible` is a dict `station_id -> list[bool]` (one list per station) instead of a single list.
- `EnsembleSummary` adds `target`, `flank_prob`, `config_version`; arrival quantiles are datetimes (`TimeQuantiles`).
- `Assignment` adds `risk_value` and `constraints_applied` so every decision logs the risk and constraints used.
- Job `size_mb` is megabytes; `JobQueueConstraints` wraps jobs + moratoria + station capacities with `mission_id` and `as_of`.

## Change process
See CONTRIBUTING.md. Always bump `CONTRACT_VERSION` and regenerate `data/snapshots/`.
