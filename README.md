# HELIOS

A 3D digital twin of the Sun-Earth-Mars system that forecasts how coronal mass ejections (CMEs) and orbital
geometry jointly affect spacecraft communications, then uses a **verified agent crew** to replan mission schedules.
Backtested on historical storms against baseline planners.

**Three rules the whole repo follows**
1. **Physics first, LLM second.** Agents only call deterministic tools; every number in a brief is bound to a tool output.
2. **`as_of` everywhere.** Every data/physics/scheduler call ignores anything published after `as_of` (no hindsight).
3. **Offline by default.** Tests, CI and demos run from `data/snapshots/` with no network and no LLM key.

## Team split
| | Owns | Folders |
|---|---|---|
| **Person A** | Data ingestion, geometry, DBM ensemble, assimilation, risk fusion, scheduler, benchmarks | `core/` (except contracts), `tests/physics/` |
| **Person B** | FastAPI tool layer, DB + audit log, agent state machine, verifier, 3D/operator UI | `server/`, `frontend/`, `tests/agents_e2e/`, `tests/api/` |
| **Both** | `core/contracts/`, `data/snapshots/` | changes need both reviews |

Details: [docs/WORK_DIVISION.md](docs/WORK_DIVISION.md) · [docs/TASKS.md](docs/TASKS.md) · [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/CONTRACTS.md](docs/CONTRACTS.md) · [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)

## Quick start
```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"          # add ,solver for OR-Tools
cp .env.example .env
make test                        # offline; must pass before every PR
make api                         # FastAPI on :8000  (GET /health)
python -m scripts.demo_api_replay # Offline API replay demo (2023-11-22 CME, synthetic queue)
python -m scripts.demo_agent_run  # Offline full agent-crew replay demo (RecordedLLM/RuleLLM)
cd frontend && npm install && npm run dev   # UI on :5173, proxies /api -> :8000
```

Example API call sequence (with `X-Replay-Session` header):
1. `POST /replay` `{"cme_id": "2023-11-22T21:36:00-CME-001", "start_clock": "2023-11-23T19:00:00Z", "obs_mode": "latency", "obs_latency_h": 2.0}`
2. `POST /ensembles` `{"cme_id": "2023-11-22T21:36:00-CME-001", "target": "earth"}`
3. `POST /plans` `{"queue": <JobQueueConstraints>, "ensemble_ids": ["<ens_id>"]}`
4. `POST /replay/{id}/step` `{"hours": 35.5}` -> `POST /ensembles/{id}/assimilate` -> `POST /plans` (with `frozen_plan_id`) -> `GET /plans/{id}/diff?against=<prior_plan_id>` -> `GET /tool_calls?plan_id=<id>`

## What already works in this scaffold
- Pydantic contracts for all 5 shared interfaces (`core/contracts/`) with validation + round-trip tests
- Vectorised drag-based model with closed form + bisection arrival solver, validated against an independent numerical integrator
- Importance reweighting, ESS, systematic resampling (`core/physics/assimilation.py`)
- Provenance guard that rejects unbound numbers in agent briefs (`server/agents/provenance.py`)
- Network-blocking test fixture that enforces the offline rule
- Backend-agnostic `HeliosRepository` (`server/db/`) with `SQLiteRepository` and `DynamoDBRepository` (`HELIOS_DB_BACKEND=sqlite|dynamodb`), write-once audit tables (`tool_call`, `plan_status_event`, `approval`), and `by_plan_id` GSI
- Audited FastAPI tool layer (`server/api/`) with `{tool_call_id, tool, as_of, config_version, result}` envelope, UTC `as_of` validation (blocking 2024+), `Authorization: Bearer` / `X-Approver-Token` approval gate, and async `POST /runs` (`HELIOS_RUN_WORKER=thread|lambda`)
- Deterministic agent crew (`server/agents/`): `Trigger -> Watcher -> Forecaster -> Planner -> RedTeam -> Verifier -> Briefer -> AwaitApproval` (max 3 revision loops). Red Team classifies each failing `(job, storm scenario)` as `AVOIDABLE` (a passing window exists before deadline) or `UNAVOIDABLE` (no passing window exists; computes smallest whole-hour deadline extension up to 48h). After revision loops, any avoidable failure escalates to `needs_human` (still producing a provenance-checked brief); only unavoidable failures proceed to `awaiting_approval` with `plan.accepted_risks`. Approving a plan with `accepted_risks` via `POST /plans/{id}/approve` requires `acknowledged_risk_ids` containing every accepted risk ID (otherwise HTTP 422), while rejection requires no acknowledgement.
- AWS SAM deployment stack (`deploy/template.yaml`, `deploy/Dockerfile`, `deploy/check_no_2024.py`, `deploy/README.md`) with 1 RCU / 1 WCU DynamoDB tables (9 RCU / 9 WCU total), S3 artifacts bucket, SSM approver token, 7-day CloudWatch log retention, budget alarm, and build-time 2024 data guard
- CI (ruff + pytest + frontend build), PR template, CODEOWNERS

## What is intentionally NOT here
Real data. Build it with `make snapshot` (Person A). Nothing in `data/snapshots/` should ever be hand-invented.

Product spec: keep the PRD in `docs/` (export the PRD doc as PDF to `docs/HELIOS_PRD.pdf`).

## Results (Validation 2022–2023 only; Protocol v1.4)

No 2024 test-split result exists unless `docs/results/final_2024.txt` is committed.

### Validation results on 2022–2023 TRAIN (synthetic queues)
- Under `benchmark-protocol-v1.4`, HELIOS improves `on_time_utility` over both Naive (`+37.43 [+3.0, +70.7]` in 2022; `+33.96 [+9.9, +57.4]` in 2023) and Rule-based (`m=3h`), capturing `51.1%` (2022) and `59.2%` (2023) of the Oracle–Naive gap on `hits + clean false alarms`.
- Replanning after STEREO-A shock assimilation (`latency` / `idealized` modes) yields additional paired `on_time_utility` gains over static HELIOS on 2023.

### Known limitations & non-claims
- **Synthetic jobs:** Job queues are synthetic arrival-straddling schedules (`core/benchmarks/jobs_generator.py`), not real spacecraft telemetry.
- **Truth is a model:** Ground truth is a 24h post-IPS degradation mask (`core/benchmarks/truth.py`) plus geometry occlusion/moratoria.
- **Shared disturbance-duration assumption:** Planner and truth mask both use `disturbance_duration_h = 24h` by default; cross-matrix sensitivity `{12, 24, 36}h` is reported explicitly.
- **In-sample calibration on 2022–2023:** `priors-v1.1` (`config/dbm_priors_v1_1.json`) was fit/inflated on 2022–2023 TRAIN; 2024 is the only out-of-sample test year.
- **No demonstrated critical-command safety gain:** Paired `HELIOS - Naive` critical-command exposure is statistically indistinguishable from zero (`+0.029h` in 2022, `0.000h` in 2023).
- **DONKI publication lag removes most upstream observations in `published` mode:** In real-time `published` mode (`IPS.submission_time <= as_of`), most STEREO-A shocks are published days after Earth arrival.

## Demo (60-Second Walkthrough)

![HELIOS Heliocentric Twin](docs/figures/ui-twin-webgl-desktop.png)

1. **0–15 s (`Twin`):** Open the app in demo mode (`VITE_DEMO_MODE=1`) at `2023-11-23T19:00:00Z`. Point out the always-visible banner (`Synthetic jobs. Heuristic risk weights. Mode: latency`), the Sun–Earth–Mars geometry, the CME `p05`/`p50`/`p95` uncertainty cone, ~500 ensemble points, and the Earth–Mars risk link. Toggle `Distance scale: compressed` ↔ `linear` and `Renderer: 3D WebGL` ↔ `2D SVG`.
2. **15–30 s (`Timeline`):** Switch to **Timeline** and click `2023-11-25T06:30Z (STEREO-A Latency)` (or drag the scrubber). Notice the real Earth shock (`2023-11-25T07:59Z`) remains hidden before the clock; check **Reveal truth (hindsight)** to see it flagged as `[HINDSIGHT — AFTER CLOCK]`.
3. **30–45 s (`Agent Console`):** Switch to **Agent Console**, inspect the 16-event trace (`Trigger -> Watcher -> Forecaster -> Planner <-> RedTeam/Verifier -> Briefer -> Escalation`), the Red Team `AVOIDABLE` classification on `disturbance_36h`, and click any highlighted value in the **Operator Brief** to open the **Tool Call Drawer** with its `tool_call_id` and `output_hash`.
4. **45–60 s (`Plan & Approval` & `Results`):** Switch to **Plan & Approval** to view the plan diff, required risk acknowledgements, and the `"Agents cannot approve plans"` governance note (approver token stays in memory only). Finish on **Results** to show the 2022–2023 validation summary and explicit limitations.
