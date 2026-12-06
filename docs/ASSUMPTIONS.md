# Assumptions and heuristics register

Anything here is an **assumption, not a learned result**. Show these in the UI and in the benchmark report.

| Item | Default | Where | Status / rationale |
|---|---|---|---|
| DBM start distance r0 | 21.5 solar radii | `core/physics/dbm.py` | Matches DONKI `time21_5` reference height (configurable via `r0` / `r0_km`) |
| gamma prior | log-uniform 0.1e-7 to 2e-7 1/km | `Priors` | Literature range; to be calibrated on matched events |
| Solar wind w prior | N(400, 50) km/s, clipped 250-700 | `Priors` | Heuristic; calibrate |
| DONKI speed uncertainty | 10% | `Priors.v0_rel_sigma` | Heuristic |
| SEP-angle thresholds | degraded < 5.0 deg, moratorium < 2.2 deg (0.0h pad) | `core/physics/geometry.py` | Heuristic thresholds; `2.2` deg brackets the Nov 11–25, 2023 Mars conjunction moratorium |
| Occlusion angular margin | 0.1 deg beyond Sun/Moon/Mars disk | `core/physics/geometry.py` | Heuristic corona/pointing margin |
| Deep-space station sites | Goldstone, Madrid, Canberra (~120 deg apart), min_el = 10 deg | `core/physics/geometry.py` | Approximate DSN coordinates; configurable |
| CME direction & flank heuristics | sigma_lon=10 deg, sigma_lat=5 deg, sigma_half_angle=5 deg, flank_margin=10 deg | `core/physics/ensemble.py` | Heuristic cone uncertainty & flank definition; calibrate on matched events |
| Shock assimilation heuristics | obs_sigma_h=3.0 h, obs_latency_h=2.0 h, min_ess=25, resample_ratio=0.5, jitter_frac=0.05, obs_mode=published/latency/idealized | `core/physics/ensemble.py` | `published` gates on `IPS.submission_time <= as_of`; `latency` gates on `event_time + obs_latency_h <= as_of` (2.0 h heuristic to be justified with a cited source); `idealized` gates on `event_time <= as_of`; regularized resampling adds 5% kernel jitter (post-jitter uniqueness carries no information, so `ess_before` and `n_unique_before_jitter` are the diversity diagnostics); STEREO-A uses Horizons `ObserverTrack` |
| One-to-one CME-shock matching | Exclude multi-CME shocks and duplicate CME-location shocks from metrics | `core/physics/matching.py` | Ambiguous shocks (e.g. `2023-11-30T23:29:00-IPS-001` linked to 2 CMEs) are flagged and listed separately rather than double-counted |
| Link-risk weights k_i (geom, los_cme, local, ground) | TBD (versioned config) | `core/risk_scheduler` | Heuristic; run sensitivity sweep |
| Mars Nov 2023 conjunction dates | 2023-11-11 to 2023-11-25 (moratorium) | `tests/physics` | Verified vs NASA JPL announcement: https://www.jpl.nasa.gov/news/nasas-mars-fleet-will-still-conduct-science-while-lying-low/ |
| DONKI fallback publication lags | CME 4h, CMEAnalysis 4h, IPS 2h, FLR 1h, GST 3h, SEP 1h | `core/ingestion/config.py` | Conservative heuristic lags applied when `submissionTime` is missing (`as_of_basis="fallback_lag"`) |
| Station sites | 3 deep-space sites ~120 deg apart | geometry config | Configurable |

Honesty rules: missions and job queues are synthetic; no claim that k_i are fitted; report sample sizes; report results where HELIOS loses.
