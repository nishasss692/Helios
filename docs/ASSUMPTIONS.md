# Assumptions and heuristics register

Anything here is an **assumption, not a learned result**. Show these in the UI and in the benchmark report.

| Item | Default | Where | Status / rationale |
|---|---|---|---|
| DBM start distance r0 | 21.5 solar radii | `core/physics/dbm.py` | Matches DONKI `time21_5` reference height (configurable via `r0` / `r0_km`) |
| gamma prior | log-uniform 0.1e-7 to 2e-7 1/km | `Priors` | Literature range; to be calibrated on matched events |
| Solar wind w prior | N(400, 50) km/s, clipped 250-700 | `Priors` | Heuristic; calibrate |
| DONKI speed uncertainty | 10% | `Priors.v0_rel_sigma` | Heuristic |
| SEP-angle thresholds | degraded < ~5 deg, severe < ~2-3 deg | geometry config | Mission-specific; anchor to a published source before claiming |
| Link-risk weights k_i (geom, los_cme, local, ground) | TBD (versioned config) | `core/risk_scheduler` | Heuristic; run sensitivity sweep |
| Mars Nov 2023 conjunction dates | verify vs NASA announcement | `tests/physics` | Do not hard-code without a source |
| Station sites | 3 deep-space sites ~120 deg apart | geometry config | Configurable |

Honesty rules: missions and job queues are synthetic; no claim that k_i are fitted; report sample sizes; report results where HELIOS loses.
