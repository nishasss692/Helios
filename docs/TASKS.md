# Task board (ordered by dependency, no dates)

## Together (do first)
- [ ] Review/freeze `core/contracts/` (see docs/CONTRACTS.md deviations)
- [ ] Commit the Day-1 fixture: Nov 2023 Mars conjunction + 2 historical CMEs
- [ ] Replace CODEOWNERS placeholders, enable branch protection

## Person A
- [x] Reference DBM + arrival solver + tests; assimilation primitives
- [ ] A1 ingestion: DONKI/SWPC connectors, raw store, normaliser (explicit nulls, publication history), `make snapshot`
- [ ] A2 geometry (Skyfield DE440s): SEP angle, light-time, occlusion, station visibility, conjunction + moratorium windows; validate vs Horizons
- [ ] A3 ensemble packaging: hit/flank/miss, quantiles -> `EnsembleSummary`, `.npz` + seed; assimilation wired to contracts; event matcher + prior calibration
- [ ] A4 risk fusion R=1-prod(1-k_i p_i) with versioned weights; greedy scheduler, then optional OR-Tools
- [ ] A5 benchmark harness: synthetic queues, Naive / Rule-based / HELIOS / ablations, bootstrap CIs, k_i sweep

## Person B
- [x] Provenance guard + tests; FastAPI skeleton with /health
- [ ] B1 DB schema + append-only audit log; all typed endpoints; authenticated approval gate
- [ ] B2 agent state machine, structured outputs, Red Team, `check_constraints`, golden-scenario tests
- [ ] B3 3D twin (ephemeris, CME shell, instanced ensemble, risk-coloured links), timeline scrubber, trace console, plan diff + approval, benchmark dashboard

## Integration checks
1. Frontend renders real ephemeris + ensemble points from A's engine through the API
2. A replayed CME triggers a full agent run ending in a verified, human-approvable plan
3. Offline end-to-end demo from one command, with shrinking cone after shock assimilation and Red Team revision
4. CI regression benchmark thresholds + golden-scenario suite green
