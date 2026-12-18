# Prompts for Antigravity

Paste ONE prompt per person. Use planning mode (plan first, review it, then let the agent implement). Review every diff before merging.
The repo's `AGENTS.md` and `.agent/rules/helios.md` carry the permanent rules; these prompts only set the task.

---
## 0. Shared kickoff (first agent session, either person)

```
You are working in the HELIOS repo. First read README.md, AGENTS.md, docs/ARCHITECTURE.md, docs/CONTRACTS.md,
docs/ASSUMPTIONS.md, docs/TASKS.md and docs/WORK_DIVISION.md. Then run `pip install -e ".[dev]"` and `python -m pytest -q`
and confirm everything passes before changing anything.

Do NOT write feature code yet. Produce a short implementation plan for the task list assigned to me below, list any
ambiguities or contract problems you find (especially in docs/CONTRACTS.md "deliberate deviations"), and wait for my approval.
Never invent data. Never put physics in server/agents. Every function that reads time-dependent data takes `as_of`.
```

---
## 1. Person A: physics, data, scheduling, benchmarks

```
Role: Person A. You own core/ (except core/contracts/, which needs both owners) and tests/physics/. Do not touch server/ or frontend/.

Work in this order, one branch and PR per item (feat/a-<name>), tests included, offline-only:

1. Ingestion (core/ingestion): DONKI connectors for CME, CME analyses, interplanetary shocks, flares, geomagnetic storms, SEP;
   optional NOAA SWPC solar wind. Store every raw payload immutably with fetch time + request params. Normalise into internal
   Pydantic schemas with explicit nulls (never 0) and keep every analysis's publication time so `as_of` filtering is exact.
   Provide `python -m core.ingestion.snapshot --out data/snapshots/` that builds a fully offline dataset, and a loader that serves
   from it when HELIOS_OFFLINE=1. Unit-test with recorded sample payloads only (no live calls in tests).
2. Geometry (core/physics/geometry.py): Skyfield + DE440s. 10-minute configurable series for Sun/Earth/Moon/Mars: SEP angle,
   one-way light-time, Sun/planet occlusion flags, visibility from 3 configurable stations ~120 deg apart, conjunction detection
   with configurable moratorium windows. Output the GeometrySeries contract. Validate against JPL Horizons within a stated
   tolerance and reproduce the mid-November 2023 Mars solar conjunction (verify exact dates against NASA's announcement; do not hard-code unsourced dates).
3. Ensemble packaging: extend core/physics/dbm.py to hit/flank/miss classification (direction + half-angle), quantiles
   (5/25/50/75/95), speed distribution, .npz persistence with seed, and output EnsembleSummary. Keep 5,000 members < 300 ms.
4. Assimilation + calibration: wire core/physics/assimilation.py to EnsembleSummary (prior_ref, ess), re-project to targets;
   event matcher between DONKI CMEs and observed shocks; calibrate gamma/w priors with a chronological train/test split;
   report matched sample size and fall back to broad priors if sparse.
5. Risk + scheduler (core/risk_scheduler): R = 1 - prod(1 - k_i p_i) from p_geom, p_los_cme, p_local, p_ground with a versioned
   config of weights (label every weight a heuristic in docs/ASSUMPTIONS.md); greedy value-density scheduler first (deterministic,
   explains every infeasible job, logs risk + constraints per assignment), OR-Tools solver as an optional second backend.
6. Benchmarks (core/benchmarks): seeded synthetic job queues; Naive, Rule-based (fixed margin around DONKI's estimate), HELIOS and
   ablations; MAE, CRPS, 80% coverage, PIT, delivered value, critical commands exposed; bootstrap CIs; k_i sensitivity sweep.
   Report results honestly, including where HELIOS loses.

Acceptance: `make lint && make test` green offline; same inputs + seed => identical outputs; every public function honours `as_of`.
At the end of each item, summarise what changed, what is still heuristic, and any contract change you need Person B to review.
```

---
## 2. Person B: API, agents, UI

```
Role: Person B. You own server/, frontend/, tests/agents_e2e/ and tests/api/. Do not edit core/ (call it through typed tools) and do not
change core/contracts/ without flagging it for Person A.

Work in this order, one branch and PR per item (feat/b-<name>), tests included, offline-only (no LLM key needed in tests):

1. DB + audit log (server/db): SQLAlchemy models for cme_event, cme_analysis, shock_event, ensemble, observation, mission, job,
   risk_series, plan, run, tool_call, approval, config_version, benchmark_run/result. tool_call, run and approval are append-only.
2. Tool API (server/api): typed FastAPI endpoints listed in docs/ARCHITECTURE.md. Each takes `as_of`, returns a tool_call_id, and logs
   inputs/outputs/duration_ms. Until Person A's engines land, serve from stub adapters that return contract-valid objects loaded from
   data/snapshots/. Add authenticated approve/reject; a plan can only go proposed -> approved via a human approval row.
3. check_constraints (server/agents/constraints.py): pure Python hard rules: conjunction moratoria, station windows, bandwidth caps,
   loss ceilings, with clear violation messages. Extend the existing provenance.py rather than rewriting it.
4. Agent state machine (server/agents): Trigger -> Watcher -> Forecaster -> Planner -> Red Team -> Verifier -> Briefer -> Human approval.
   Deterministic transitions; LLM nodes use structured JSON validated by Pydantic, low temperature, versioned prompts, <=3 bounded
   retries, max 3 Planner<->Verifier loops then escalate. Agents only call tools; feed text is quoted data, never instructions.
   Put the LLM behind an interface with a recorded-fixture implementation so tests run without a key.
5. Golden-scenario tests (tests/agents_e2e): correct tool routing, seeded constraint violation is blocked, unbound-number brief is
   rejected, Red Team failure forces a plan revision, prompt-injection text in a DONKI note is ignored.
6. Frontend (frontend/src): 3D twin with ephemeris-driven positions, CME shell, instanced ensemble points (render 250-500), cone
   narrowing prior vs posterior, risk-coloured Earth->probe links; simulation-clock scrubber syncing scene + timeline + plan; 2D
   fallback; agent trace console (SSE); plan diff + Red Team table + clickable provenance numbers; benchmark dashboard. Always show the
   banner: missions/jobs are synthetic, risk weights are heuristic.

Acceptance: `make lint && make test` and `cd frontend && npm run build` green; no physics or schedule maths anywhere in server/agents;
every displayed number traces to a tool_call_id. At the end of each item, summarise changes and anything you need from Person A.
```
