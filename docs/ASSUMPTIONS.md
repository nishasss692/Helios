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
| Spread inflation (`priors-v1.1`) | `spread_inflation_k=1.57` (2022–2023 refit; 2022-only `k=1.74`) | `config/dbm_priors_v1_1.json` | Scales member deviations from median; improved 2023 90% coverage (`0.67 -> 0.84`) with `+0.01h` CRPS change |
| Link-risk weights k_i (geom, los_cme, local, ground) | `geom=0.85, los_cme=0.50, local=0.70, ground=0.40` (`risk-v0`) | `config/risk_weights_v0.json` | Unfitted heuristic weights in `R = 1 - prod(1 - k_i * p_i)`; sensitivity sweep pending |
| Risk component heuristics (`risk-v0`) | `p_geom` clear=5 deg / severe=2 deg (0.5); `los_cme` sep<15 deg (20 pts); `duration=24h`; `ground` ref=1000 km/s; `p_hit_floor=0.5`; `bw=50 MB/h` | `core/risk_scheduler/risk.py` | Piecewise-linear `p_geom`; `p_hit_floor` applies only when ENLIL `is_earth_associated=True`; all heuristic |
| Mars Nov 2023 conjunction dates | 2023-11-11 to 2023-11-25 (moratorium) | `tests/physics` | Verified vs NASA JPL announcement: https://www.jpl.nasa.gov/news/nasas-mars-fleet-will-still-conduct-science-while-lying-low/ |
| DONKI fallback publication lags | CME 25.43h, CMEAnalysis 19.03h, IPS 301.23h, GST 59.84h, SEP 51.00h, FLR 1.00h | `core/ingestion/config.py` | Conservative heuristics from 2022–2023 TRAIN p90 lags (`FLR` 404 so kept at 1h); never fired on 2022–2024 data since `submissionTime` was 100% present |
| Station sites | 3 deep-space sites ~120 deg apart | geometry config | Configurable |
| Scheduler v1.3/v1.4 (`benchmark-protocol-v1.4`) | `lateness_weight=0.0`, lowest-risk-window selection (`risk_aversion` > 0 is rank-preserving), `high_risk_fallback` for critical commands | `core/risk_scheduler/scheduler.py`, `config/benchmark_protocol_v1_4.json` | Candidate slots enforce `h + 1h <= deadline` (`late_delivery` = count with `window_end > deadline`, 0 in normal runs); `lateness_weight=0.0` aligns with `on_time_utility`; with `lateness_weight=0.0` and `n_hours=1` critical commands, any `risk_aversion > 0` selects the same lowest-risk window under the `r_total` ranking (no trade-off frontier, only `0` vs `>0`), while `high_risk_fallback` schedules the lowest-risk feasible window rather than leaving critical jobs unscheduled |
| Clean false alarms (`benchmark-protocol-v1.2`) | `false_alarm_exclusion_window_days=3.0` | `core/benchmarks/run_benchmark.py` | ENLIL Earth estimates with NO Earth IPS (linked or not, ambiguous or not) within `+-3 days` of predicted arrival; rest marked uncertain and excluded from headline metrics |

Honesty rules: missions and job queues are synthetic; no claim that k_i are fitted; report sample sizes; report results where HELIOS loses.

## Known limitations
- **Coverage below nominal without inflation:** Uninflated `priors-v1` achieved `0.67` 90% coverage on 2023 (`n=43`); `k=1.74` (2022-fit) raised 2023 90% coverage to `0.84` at the cost of wider intervals (`24.2h -> 42.0h`).
- **Small sample sizes:** Calibration and validation use `33` (2022) and `43` (2023) clean 1-to-1 Earth-matched events (`72` combined with ENLIL runs), so bootstrap CIs remain wide.
- **Negative Brier skill on hit probability:** On 2023 (`43` hits + `27` ENLIL non-hits), `BSS = -0.50` (`Brier = 0.355` vs `Brier_clim = 0.237`). The circular-cone HEEQ hit model under-predicts hits at low `hit_prob` (`[0.0, 0.2)` empirical rate `0.52`), and `22/27` "non-hits" actually had an unlinked or ambiguous Earth IPS within `±3 days` of ENLIL arrival.
- **Fitted parameters are statistical, not physical:** E.g., `w_mean = 521.9 km/s` compensates for simplified 1D DBM drag and missing CME–CME interaction physics rather than representing true ambient solar wind speed.
- **LOS CME shell & benchmark truth model:** `p_los_cme` models each CME as a finite radial shell `[r(t - duration_h), r(t)]` rather than an infinite cone; benchmark truth marks `[obs_shock_time, obs_shock_time + 24h)` + geometry occlusion/moratoria as degraded, using synthetic arrival-straddling job queues (`config/benchmark_protocol_v1_1.json`) rather than real spacecraft telemetry/link-margin logs.
