# HELIOS: 2-Person Work Division & Execution Plan

> **Context:** This document breaks down the build of **HELIOS** for a 2-person self-paced portfolio team running on standard CPU-only hardware with local/offline snapshot support. It aligns directly with `HELIOS Product Requirements Document.pdf` and `HELIOS_IDEA.md`.

---

## 1. Division Strategy & Guiding Rules

To avoid merge conflicts and blocking dependencies, the codebase is split cleanly along a **Computation Engine vs. Orchestration & Interface** boundary:

* **Person A (Physics, Data, Scheduling & Benchmarks):** Owns all deterministic domain math, NASA data ingestion/snapshots, CME ensemble propagation, risk fusion, job scheduling, and historical backtesting.
* **Person B (Backend API, Verified Agents & 3D/Operator UI):** Owns the FastAPI tool layer, database persistence/audit logs, the deterministic agent state machine (`Watcher` → `Briefer`), provenance/constraint guardrails, and the React + Three.js operator interface.

### Non-Negotiable Shared Rules
1. **Physics First, LLM Second:** Person B's agents never compute orbital angles, CME arrival times, risk scores, or schedules—they only invoke Person A's deterministic Python modules via typed Tool API contracts.
2. **Strict `as_of` Time-Travel Enforcement:** Every data query, physics call, and scheduler run accepts an `as_of` timestamp and ignores any record published after `as_of`.
3. **Contract-First Parallel Work:** Both developers agree on JSON schemas and commit a frozen **Day-1 Fixture Snapshot** (containing the November 2023 Mars solar conjunction + 2 historical CME events) so Person B can build the API, agents, and 3D UI immediately while Person A refines physics and calibration.

---

## 2. Detailed Role Breakdown

### Person A: Physics, Data & Scheduling Core
**Primary Stack:** Python, NumPy, SciPy, Skyfield (`DE440s`), Pandas, OR-Tools (optional optimized solver), SQLite/NumPy `.npz`.

#### A1. Data Ingestion & Offline Snapshot Engine
* Build connectors for **NASA DONKI** (CMEs, CME analyses, interplanetary shocks, solar flares, geomagnetic storms, SEP events) and optional **NOAA SWPC** solar-wind/L1 records.
* Store every raw external API payload immutably with fetch timestamp and request parameters.
* Build the normalization layer mapping inconsistent DONKI fields into clean internal schemas (explicit `null`s, never silent `0`s) while preserving multi-analysis publication history for `as_of` filtering.
* Implement a single-command **Snapshot Builder** and offline mode so demos, CI, and benchmarks run with zero internet access.

#### A2. Orbital Geometry Engine (`Skyfield`)
* Compute 10-minute (configurable) time series for Sun, Earth, Moon, and Mars:
  * Sun-Earth-Probe (SEP) angle
  * One-way light-time delay
  * Solar and planetary line-of-sight occlusion flags
  * Ground-station visibility across 3 configurable deep-space stations ($\approx 120^\circ$ apart in longitude)
  * Solar conjunction detection and configurable commanding moratorium windows
* **Validation Target:** Reproduce the mid-November 2023 Mars solar conjunction and verify SEP angles and light-time against JPL Horizons within tolerance.

#### A3. CME Propagation & Data Assimilation Engine
* Implement the vectorized **Drag-Based Model (DBM)** in NumPy:
  $$\frac{dv}{dt} = -\gamma (v - w)|v - w|$$
  supporting closed-form arrival root-finding across **5,000 ensemble members in under 300 ms** on a laptop CPU, saved as compressed `.npz` arrays with recorded RNG seeds.
* Output arrival-time samples, hit/flank/miss classification, arrival speed distributions, and quantiles (`5th`, `25th`, `50th`, `75th`, `95th`).
* Implement **Bayesian Importance Reweighting (Data Assimilation)** when upstream spacecraft or L1 observations detect a shock, tracking Effective Sample Size (ESS), resampling when needed, and outputting both prior and posterior quantiles.
* Implement historical event matching and DBM prior calibration (with honest fallback to broad priors and explicit sample-size reporting if matched events are sparse).

#### A4. Link-Risk Fusion & Risk-Aware Scheduler
* Compute hourly mission link risk:
  $$R(m, h) = 1 - \prod_i (1 - k_i \cdot p_i)$$
  combining deterministic geometry degradation (`p_geom`), line-of-sight CME crossing (`p_los_cme`), spacecraft shock/particle risk (`p_local`), and Earth ground disturbance (`p_ground`) using versioned, documented heuristic weights $k_i$.
* Build the deterministic job scheduler supporting actions: `Transmit now`, `Hold until`, `Split the downlink`, `Use relay`, and `Defer`.
* Implement both a fast deterministic greedy value-density baseline and an optional OR-Tools constraint solver, ensuring:
  * Identical inputs + seed always produce identical plans.
  * Every assignment logs the risk value and constraint set used.
  * Infeasible jobs return explicit human-readable explanations rather than silent drops.

#### A5. Historical Backtest & Benchmark Harness
* Build a seeded synthetic mission job-queue generator (critical commands, science downlinks, routine telemetry).
* Evaluate **Naive** (geometry-only), **Rule-Based** (fixed margin around DONKI's single estimate), **HELIOS**, and **Ablations** (no assimilation, no calibration, greedy vs. OR-Tools) across chronological train/test splits with bootstrap confidence intervals and sensitivity sweeps over $k_i$.

---

### Person B: Backend API, Verified Agents & 3D/Operator UI
**Primary Stack:** FastAPI, SQLite/SQLAlchemy, Pydantic, Structured-Output LLM Client, React, Tailwind CSS, Three.js.

#### B1. Database Persistence, Audit Log & Tool API (FastAPI)
* Implement relational schemas (`cme_event`, `cme_analysis`, `shock_event`, `ensemble`, `observation`, `mission`, `job`, `risk_series`, `plan`, `run`, `tool_call`, `approval`, `config_version`, `benchmark_run`).
* Expose typed OpenAPI endpoints (`/events`, `/geometry`, `/ensembles`, `/ensembles/{id}/assimilate`, `/risk`, `/plans`, `/plans/{id}/diff`, `/plans/{id}/approve`, `/plans/{id}/reject`, `/runs`, `/runs/{id}/stream`, `/replay`, `/benchmarks`, `/config`).
* Ensure every tool invocation logs a unique `tool_call_id`, inputs, outputs, latency (`duration_ms`), and `as_of` timestamp in an append-only audit log.
* Enforce authenticated human approval before any plan transitions from `proposed` to `approved`.

#### B2. Deterministic Agent Crew & Safety Guardrails
* Build the state-machine orchestrator (not a free-form loop) with versioned prompts, low temperature, structured JSON schema validation, bounded retries (max 3 Planner–Verifier loops), and token/prompt caching:
  `Trigger` $\rightarrow$ `Watcher` $\rightarrow$ `Forecaster` $\rightarrow$ `Planner` $\rightarrow$ `Red Team` $\rightarrow$ `Verifier` $\rightarrow$ `Briefer` $\rightarrow$ `Human Approval Gate`
* **Red Team Engine:** Stress-test proposed plans against early arrival ($\le$ 5th percentile), higher-than-nominal CME speed, missing upstream observations, and ground-station outages; require Planner fixes or documented risk acceptance.
* **Hard Constraint & Provenance Verifier (`check_constraints` & `check_provenance`):**
  * Enforce conjunction moratoria, station windows, bandwidth caps, and loss ceilings in pure Python code.
  * Require the `Briefer` to write numbers strictly as bound tokens (e.g., `{{tc_0142.arrival.p50}}`), rendering verified values server-side and rejecting any brief with unbound numeric literals.
  * Treat external feed text (such as DONKI notes) strictly as quoted data to prevent prompt injection.
* Build the CI **Golden-Scenario Test Suite** verifying tool routing, seeded constraint blocking, unbound-number rejection, and Red Team plan revisions.

#### B3. Interactive 3D Twin & Operator Console (React + Three.js)
* **3D Sun–Earth–Mars Twin:**
  * Position bodies from ephemeris time series; toggle between linear and compressed distance scales.
  * Render CMEs as expanding translucent directional shells and ensemble uncertainty as thinned/instanced point clouds (~250–500 rendered points) showing the cone narrowing before vs. after assimilation.
  * Draw Earth-to-spacecraft communication links colored green/amber/red by hourly risk and broken during occlusion.
* **Synchronized Timeline & Controls:**
  * Build a unified simulation-clock scrubber (`as_of` / replay playback) that updates the 3D scene, hourly risk heatmap, and active plan simultaneously, plus a 2D timeline fallback for low-end devices.
  * Include a "What-If" arrival shift slider and editable synthetic job queue.
* **Operator Decision & Audit Views:**
  * **Agent Trace Console:** Live SSE stream of agent states, tool calls, inputs/outputs, and runtimes.
  * **Plan & Approval View:** Side-by-side plan diff, Red Team stress-test table, clickable provenance numbers linked to source `tool_call_id`s, and Approve/Reject controls.
  * **Benchmark Dashboard:** Interactive display of MAE, CRPS, interval coverage, delivered value, and ablations—including honest disclaimers that missions/jobs are synthetic and risk weights are heuristic.

---

## 3. Shared Interface Contracts (Day-1 Agreement)

Both developers interact strictly through versioned Python interfaces and Pydantic models in a shared `core/contracts/` package:

| Contract Name | Producer | Consumer | Key Fields |
| :--- | :--- | :--- | :--- |
| `GeometrySeries` | Person A | Person B (API, 3D UI) | `mission_id`, `timestamps[]`, `positions_au{}`, `sep_angle_deg[]`, `light_time_s[]`, `occluded[]`, `station_visible[]`, `conjunction_windows[]` |
| `EnsembleSummary` | Person A | Person B (Forecaster, 3D UI) | `ensemble_id`, `cme_id`, `as_of`, `n`, `seed`, `hit_prob`, `quantiles_arrival{p05..p95}`, `quantiles_speed{}`, `thinned_points_ref`, `prior_ref?` |
| `RiskSeries` | Person A | Person B (Planner, Timeline) | `mission_id`, `as_of`, `config_version`, `hours[]`, `r_total[]`, `p_geom[]`, `p_los_cme[]`, `p_local[]`, `p_ground[]` |
| `JobQueue & Constraints` | Person B (UI/API) | Person A (Scheduler) | `jobs[{id, type, size_mb, value, earliest_start, deadline, max_loss_prob}]`, `moratoria[]`, `station_capacities[]` |
| `SchedulePlan` | Person A | Person B (Verifier, UI) | `plan_id`, `assignments[{job_id, action, window, expected_value, loss_prob, rationale}]`, `infeasible[{job_id, reason}]` |

---

## 4. Recommended Repository Structure

```text
helios/
├── core/
│   ├── contracts/          # [SHARED] Pydantic schemas & interface protocols
│   ├── ingestion/          # [PERSON A] DONKI/SWPC fetchers, normalizers, snapshot builder
│   ├── physics/            # [PERSON A] Skyfield geometry, vectorized DBM, assimilation
│   ├── risk_scheduler/     # [PERSON A] Link-risk fusion, deterministic & OR-Tools schedulers
│   └── benchmarks/         # [PERSON A] Event matcher, synthetic queues, baselines, metrics
├── server/
│   ├── db/                 # [PERSON B] SQLite models, migrations, append-only audit store
│   ├── api/                # [PERSON B] FastAPI routes, SSE streaming, auth approval gate
│   └── agents/             # [PERSON B] State machine, prompts, Red Team, provenance verifier
├── frontend/
│   └── src/
│       ├── twin3d/         # [PERSON B] Three.js Sun-Earth-Mars scene & instanced CMEs
│       ├── timeline/       # [PERSON B] Hourly risk heatmap, scrubber, 2D fallback
│       ├── console/        # [PERSON B] Agent trace, Red Team table, plan diff & approval
│       └── benchmark/      # [PERSON B] Backtest charts, ablations, heuristic disclaimers
├── data/
│   └── snapshots/          # [SHARED] Frozen offline JSON + .npz fixtures for CI & demos
└── tests/
    ├── physics/            # [PERSON A] Horizons checks, Nov 2023 conjunction, DBM edge cases
    └── agents_e2e/         # [PERSON B] Golden scenarios, prompt-injection & provenance tests
```

---

## 5. Phased Integration Milestones (Self-Paced)

### Milestone 1: Contracts, Snapshot Fixture & Physics Core
* **Together:** Lock `core/contracts/` schemas and commit one frozen offline snapshot (Nov 2023 Mars conjunction + 2 historical CMEs).
* **Person A:** Complete DONKI ingestion, Skyfield geometry validation, and vectorized 5,000-member DBM ensemble (< 300 ms).
* **Person B:** Scaffold FastAPI routes, SQLite schema, audit logging, and initial React + Three.js scene wired to fixture data.
* **Integration Check:** Frontend renders actual ephemeris positions and ensemble points from Person A's engine via FastAPI.

### Milestone 2: Risk Fusion, Scheduler & Basic Agent Loop
* **Person A:** Deliver hourly link-risk fusion, deterministic scheduler, and baseline comparison scripts.
* **Person B:** Implement `Watcher` $\rightarrow$ `Forecaster` $\rightarrow$ `Planner` $\rightarrow$ `Verifier` $\rightarrow$ `Briefer` state machine, `{{...}}` provenance binding, and Plan Approval UI.
* **Integration Check:** Ingesting a CME in replay mode triggers a complete agent run that produces a verified, human-approvable schedule.

### Milestone 3: Upstream Assimilation, Red Team & Benchmarks
* **Person A:** Add Bayesian shock assimilation, DBM parameter calibration, and full historical backtest metrics with bootstrap confidence intervals.
* **Person B:** Add Red Team stress scenarios, timeline scrubber synchronization, "What-If" arrival slider, and the Benchmark dashboard view.
* **Integration Check:** End-to-end offline demo runs from a single command, showing shrinking uncertainty cones after shock detection and Red Team verification.

### Milestone 4: Testing, Documentation & Portfolio Polish
* **Person A:** Verify regression benchmark thresholds in CI and document calibration/heuristic assumptions clearly.
* **Person B:** Run CI golden-scenario tests (including injected constraint violations and prompt-injection checks), verify 2D timeline fallback, and polish walkthrough docs.

---

## 6. Collaboration Workflow & Git Hygiene
* **Branching:** Feature branches (`feat/a-dbm-ensemble`, `feat/b-verifier-provenance`) merged into `main` via pull requests.
* **Schema Changes:** Any change to `core/contracts/` requires review from both developers and regeneration of the snapshot test fixture.
* **Definition of Done:** Every merged feature must work in **offline snapshot mode** without requiring live NASA/NOAA network calls or an active LLM API key during unit/CI tests.