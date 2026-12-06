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
| Forecast time $T_f$ (calibration) | `submission_time` of first usable `CMEAnalysis` | `core/benchmarks/calibration.py` | Both ensemble and ENLIL baseline evaluated at `as_of = T_f` (latest ENLIL with `model_completion_time <= T_f`) |
| Calibrated DBM priors (`priors-v1`) | `v0_rel_sigma=0.1099`, `gamma=[1.098e-8, 9.453e-7]`, `w_mean=521.85`, `w_sigma=62.80`, `sigma_lon=8.17` | `config/dbm_priors_v1.json` | Nelder-Mead (`seed=0`, `n_members_opt=1000`, `maxiter=120`, CRNs) fit on 2022 (`n=33`), validated on 2023 (`n=43`, CRPS `8.14h` vs `9.26h` default), refit on 2022–2023 (`n=76`); 2024 untouched |
| Link-risk weights k_i (geom, los_cme, local, ground) | TBD (versioned config) | `core/risk_scheduler` | Heuristic; run sensitivity sweep |
| Mars Nov 2023 conjunction dates | 2023-11-11 to 2023-11-25 (moratorium) | `tests/physics` | Verified vs NASA JPL announcement: https://www.jpl.nasa.gov/news/nasas-mars-fleet-will-still-conduct-science-while-lying-low/ |
| DONKI fallback publication lags | CME 25.43h, CMEAnalysis 19.03h, IPS 301.23h, GST 59.84h, SEP 51.00h, FLR 1.00h | `core/ingestion/config.py` | Conservative heuristics from 2022–2023 TRAIN p90 lags (`FLR` 404 so kept at 1h); never fired on 2022–2024 data since `submissionTime` was 100% present |
| Station sites | 3 deep-space sites ~120 deg apart | geometry config | Configurable |

Honesty rules: missions and job queues are synthetic; no claim that k_i are fitted; report sample sizes; report results where HELIOS loses.
