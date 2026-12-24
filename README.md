# HELIOS

**Heliocentric Ensembles, Link-Risk & Intelligent Operations Scheduler**

HELIOS is a 3D solar-storm digital twin of the Sun–Earth–Mars system. It propagates 5,000-member coronal mass ejection (CME) drag-based ensembles, assimilates upstream interplanetary shock (IPS) observations (e.g., STEREO-A), fuses space-weather arrival probabilities with orbital geometry (solar conjunctions & occultation) into hourly communication risk, schedules mission operations under uncertainty, and runs a **verified agent crew** with cryptographic tool-call provenance and human-in-the-loop approval.

---

## Core Invariants

1. **Physics first, LLM second.** Agents contain zero physics, orbital math, or scheduling logic. They invoke audited tools, and every numeral in an operator brief is bound via `{{tc_id.result.path}}` to a stored `tool_call` output.
2. **`as_of` everywhere (no hindsight).** Every ingestion, physics, scheduling, and API query filters out events/analyses published after `as_of`. Test/holdout splits (`2024+` in [config/splits.json](config/splits.json)) are blocked by default (`HTTP 403`).
3. **Offline & deterministic by default.** Tests, CI, and Day-1 demos run from `data/snapshots/` and recorded LLM fixtures with sockets blocked and zero LLM API keys required.
4. **Human-only approval.** Agents have no `approve` tool and never see `HELIOS_APPROVER_TOKEN`. Every plan with unavoidable Red Team risks requires explicit `acknowledged_risk_ids` at approval time.

---

## System Architecture

```text
┌─────────────────────────────────────────────────────────────────────────────┐
│ 1. Data & Ephemeris                                                         │
│    NASA DONKI Snapshots (data/snapshots/) · JPL DE440s (de440s.bsp)         │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 2. Scientific & Scheduling Core (core/)                                     │
│    • Ingestion (as_of filtering, analysis deduplication, split guard)       │
│    • DBM Physics (5,000-member propagation, importance-reweighted posterior) │
│    • Geometry (Skyfield Sun/Earth/Mars positions, SEP angle, occultation)   │
│    • Risk & Scheduler (hourly link-risk fusion, utility-maximizing plans)   │
└──────────────────────────────────┬──────────────────────────────────────────┘
                                   ▼
┌─────────────────────────────────────────────────────────────────────────────┐
│ 3. Audited API & Persistence (server/api/, server/db/)                      │
│    • FastAPI Tool Layer (@audited_tool envelope + tool_call audit log)      │
│    • HeliosRepository: SQLite (local) | DynamoDB (AWS, 1 RCU / 1 WCU)       │
│    • Artifact Store: Local .npz | S3 (HELIOS_ARTIFACTS_BUCKET)              │
│    • Async Run Worker: Background Thread | AWS Lambda Self-Invoke           │
└──────────────┬───────────────────────────────────────┬──────────────────────┘
               │                                       │
               ▼                                       ▼
┌──────────────────────────────┐     ┌────────────────────────────────────────┐
│ 4. Agent Crew (server/agents)│     │ 5. Operator UI (frontend/)             │
│  Trigger → Watcher →         │     │  • Twin (3D R3F/Three.js + 2D SVG)     │
│  Forecaster → Planner ↔      │     │  • Timeline (scrubber + hindsight)     │
│  RedTeam / Verifier (≤3) →   │     │  • Agent Console + Provenance Drawer   │
│  Briefer → AwaitApproval     │     │  • Plan & Approval (in-memory token)   │
└──────────────────────────────┘     │  • Results (validation & limitations)  │
                                     └────────────────────────────────────────┘
```

### Subsystem Breakdown

- **`core/contracts/`**: Frozen Pydantic v2 schemas (`CONTRACT_VERSION = "0.1.1"`) for CME ensembles, geometry series, hourly risk series, job queues, and schedule plans.
- **`core/physics/`**: Vectorized Drag-Based Model (`dbm.py`), 5,000-member ensemble runner and Bayesian shock assimilation (`ensemble.py`, `assimilation.py`), and Skyfield ephemeris geometry (`geometry.py`).
- **`core/risk_scheduler/`**: Combines geometric occultation, line-of-sight CME intersection, local arrival probability, and ground-station visibility into `RiskSeries`, then schedules critical commands, science downlinks, and telemetry jobs.
- **`server/db/`**: Backend-agnostic `HeliosRepository` supporting `SQLiteRepository` and `DynamoDBRepository` (`HELIOS_DB_BACKEND=sqlite|dynamodb`), with write-once audit tables (`tool_call`, `plan_status_event`, `approval`).
- **`server/agents/`**: Deterministic state machine (`crew.py`) where the LLM only selects structured options from enumerated schemas (`llm.py`), Red Team evaluates 5 gating storm scenarios + 1 resilience check (`config/redteam_scenarios_v0.json`) classifying failures as `AVOIDABLE` or `UNAVOIDABLE` (with whole-hour deadline extension up to 48 h), `Verifier` enforces hard constraints, and `Briefer` renders provenance-verified briefs (`provenance.py`).
- **`frontend/`**: React + TypeScript + Three.js (`@react-three/fiber` / `@react-three/drei`) application with 5 views, accessible keyboard tabs, colour + icon/text status indicators, debounced timeline scrubbing, and `VITE_DEMO_MODE=1` static JSON support.

More details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/CONTRACTS.md](docs/CONTRACTS.md) · [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)

---

## Repository Structure

```text
Helios-1/
├── core/
│   ├── contracts/          # Frozen Pydantic v2 data contracts (0.1.1)
│   ├── ingestion/          # DONKI snapshot builder, loader, split guard
│   ├── physics/            # DBM solver, ensembles, assimilation, Skyfield geometry
│   ├── risk_scheduler/     # Link-risk fusion & deterministic scheduler
│   └── benchmarks/         # 2022–2023 TRAIN backtests, ablations, baselines
├── server/
│   ├── api/                # FastAPI endpoints, ToolRegistry, S3/local artifacts, async worker
│   ├── db/                 # HeliosRepository (SQLite & DynamoDB)
│   └── agents/             # Crew state machine, LLM adapters, provenance checker
├── frontend/
│   ├── src/                # App, helpers, and 5 view components (Twin, Timeline, Console, Approval, Results)
│   ├── e2e/                # Playwright VITE_DEMO_MODE=1 e2e suite & screenshot script
│   └── public/demo-data/   # Exported offline Day-1 replay JSON bundle
├── config/                 # Splits, DBM priors, risk weights, Red Team scenarios, benchmark protocols
├── scripts/                # Snapshot builder, benchmark runners, Day-1 demos, demo exporter
├── deploy/
│   ├── template.yaml       # AWS SAM backend stack (Lambda container, HTTP API, DynamoDB, S3, budget alarm)
│   ├── Dockerfile          # Lambda container image with de440s.bsp and 2024 data guard
│   ├── README.md           # Backend AWS SAM deploy & teardown guide
│   └── frontend/README.md  # Static S3 + CloudFront hosting guide (VITE_DEMO_MODE=1)
├── tests/                  # Offline unit, API (SQLite + moto), benchmark, and golden agent tests
└── docs/                   # Architecture, contracts, assumptions, and UI/benchmark figures
```

---

## API Reference

Every audited endpoint returns `{tool_call_id, tool, as_of, config_version, result}` and writes an immutable `tool_call` record (including errors). Requests without `as_of` or `X-Replay-Session` return `422`.

| Endpoint | Purpose |
|---|---|
| `GET /health` | Service health check |
| `GET /missions` | List configured missions (`earth-demo`, `mars-demo`, `moon-demo`) |
| `GET /cmes?as_of=` | CMEs, latest analyses, ENLIL estimates, and shocks visible at `as_of` |
| `GET /geometry?mission=&start=&end=&step_min=` | Ephemeris positions, SEP angle, light time, occultation, conjunctions |
| `POST /replay` · `GET /replay/{id}` | Create or inspect a replay session (`published` \| `latency` \| `idealized`) |
| `POST /replay/{id}/step` · `POST /replay/{id}/seek` | Advance or seek the replay clock (blocks `2024+` with `403`) |
| `POST /ensembles` · `POST /ensembles/{id}/assimilate` | Run 5,000-member prior ensemble or assimilate upstream IPS shock |
| `GET /ensembles/{id}/track?step_h=` | CME front radius (AU) vs time for `p05`, `p50`, `p95` + launch direction |
| `GET /ensembles/{id}/points?n=500` | Thinned ensemble arrival times and DBM parameters from `.npz` |
| `GET /risk?mission=&ensemble_ids=&start=&end=` | Hourly link-risk breakdown (`r_total`, `p_geom`, `p_los_cme`, `p_local`, `p_ground`) |
| `POST /plans` · `GET /plans/{id}` · `GET /plans/{id}/diff` | Schedule jobs (with optional `frozen_plan_id`), inspect plan, diff plans |
| `POST /plans/{id}/approve` · `POST /plans/{id}/reject` | Human approval/rejection (`Authorization: Bearer`, requires `acknowledged_risk_ids`) |
| `POST /runs` · `GET /runs/{id}` · `GET /runs/{id}/events` | Trigger async agent run, poll status/brief, stream or poll `run_event` trace |
| `GET /tool_calls/{id}` · `GET /tool_calls?plan_id=` | Retrieve provenance records for any brief numeral or plan |
| `GET /results` | Read-only benchmark summaries (`docs/results/`) and limitations |

---

## Setup & Local Development

### Prerequisites
- Python 3.11+
- Node.js 20+ (for `frontend/`)
- `data/ephemeris/de440s.bsp` (auto-downloaded on first Skyfield run or via CI cache)

### 1. Python Environment

**Windows PowerShell:**
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"          # add ,solver for OR-Tools
Copy-Item .env.example .env
```

**Linux / macOS:**
```bash
python -m venv .venv && source .venv/bin/activate
pip install -e ".[dev]"
cp .env.example .env
```

### 2. Environment Variables

| Variable | Default | Description |
|---|---|---|
| `HELIOS_DB_BACKEND` | `sqlite` | Persistence backend (`sqlite` or `dynamodb`) |
| `HELIOS_APPROVER_TOKEN` | *(unset)* | Required Bearer/`X-Approver-Token` secret for `/approve` & `/reject` (`503` if unset) |
| `HELIOS_RUN_WORKER` | `thread` | Async run executor (`thread` for local, `lambda` for AWS) |
| `HELIOS_ARTIFACTS_BUCKET` | *(unset)* | Optional S3 bucket for ensemble `.npz` artifacts (local dir if unset) |
| `HELIOS_ALLOW_NON_TRAIN` | *(unset)* | Set to `1` only to lift the `config/splits.json` 2024 guard |
| `VITE_DEMO_MODE` | *(unset)* | Set to `1` in `frontend/` to serve static `public/demo-data/*.json` |

### 3. Run Tests & Demos

```powershell
# Backend lint & offline test suite (129 tests)
ruff check .
python -m pytest -q

# Start FastAPI backend on :8000
uvicorn server.api.main:app --reload --port 8000

# Offline Day-1 replay demos (2023-11-22 CME, synthetic job queue)
python -m scripts.demo_api_replay
python -m scripts.demo_agent_run

# Regenerate static frontend demo bundle (frontend/public/demo-data/*.json)
python -m scripts.export_demo_data
```

### 4. Frontend Dev, Static Build, & Tests

```powershell
cd frontend
npm ci

# Live dev server (proxies /api -> http://localhost:8000)
npm run dev

# Static demo build (no backend required)
$env:VITE_DEMO_MODE = "1"
npm run build

# Unit + jsdom smoke tests (Vitest) and browser e2e (Playwright)
npm test
npx playwright test
```

### 5. Docker Containers (Backend + Frontend)

```powershell
# Build and start backend (:8000) and nginx frontend (:5173, proxying /api -> backend:8000)
docker compose up --build
```

- Backend container: [Dockerfile.backend](Dockerfile.backend) (FastAPI/Uvicorn, `de440s.bsp`, `day1` snapshot, build-time `check_no_2024.py` guard)
- Frontend container: [frontend/Dockerfile](frontend/Dockerfile) + [frontend/nginx.conf](frontend/nginx.conf) (Node 20 build -> `nginx:alpine`)

### 6. AWS Deployment Guides (Optional)
- **Backend (AWS SAM + Lambda + DynamoDB + S3):** [deploy/README.md](deploy/README.md)
- **Frontend (Static S3 + CloudFront):** [deploy/frontend/README.md](deploy/frontend/README.md)

---

## Demo (60-Second Walkthrough)

![HELIOS Heliocentric Twin](docs/figures/ui-twin-webgl-desktop.png)

1. **0–15 s (`Twin`):** Open the app in demo mode (`VITE_DEMO_MODE=1`) at `2023-11-23T19:00:00Z`. Note the always-visible safety banner (`Synthetic jobs. Heuristic risk weights. Mode: latency`), Sun–Earth–Mars geometry, CME `p05`/`p50`/`p95` uncertainty cones, ~500 instanced ensemble points, and the Earth–Mars risk link. Toggle `Distance scale: compressed` ↔ `linear` and `Renderer: 3D WebGL` ↔ `2D SVG`.
2. **15–30 s (`Timeline`):** Switch to **Timeline** and click `2023-11-25T06:30Z (STEREO-A Latency)` (or drag the debounced scrubber). Observe that the real Earth shock (`2023-11-25T07:59Z`) stays hidden before the clock; toggle **Reveal truth (hindsight)** to display it flagged as `[HINDSIGHT — AFTER CLOCK]`.
3. **30–45 s (`Agent Console`):** Switch to **Agent Console** to inspect the 16-event trace (`Trigger -> Watcher -> Forecaster -> Planner <-> RedTeam/Verifier -> Briefer -> Escalation`), the Red Team `AVOIDABLE` classification on `disturbance_36h`, and click any highlighted numeral in the **Operator Brief** to open the **Tool Call Drawer** with its `tool_call_id` and `output_hash`.
4. **45–60 s (`Plan & Approval` & `Results`):** Switch to **Plan & Approval** to review the plan diff, required risk acknowledgements, and the `"Agents cannot approve plans"` governance note (approver token stays in memory only). Finish on **Results** for the 2022–2023 validation summary and limitations.

Visual QA screenshots and fixed layout issues are documented in [docs/figures/README.md](docs/figures/README.md).

---

## Results (Validation 2022–2023 only; Protocol v1.4)

No 2024 test-split result exists unless `docs/results/final_2024.txt` is committed.

### Validation results on 2022–2023 TRAIN (synthetic queues)
- Under `benchmark-protocol-v1.4`, HELIOS improves `on_time_utility` over both Naive (`+37.43 [+3.0, +70.7]` in 2022; `+33.96 [+9.9, +57.4]` in 2023) and Rule-based (`m=3h`), capturing `51.1%` (2022) and `59.2%` (2023) of the Oracle–Naive gap on `hits + clean false alarms`.
- Replanning after STEREO-A shock assimilation (`latency` / `idealized` modes) yields additional paired `on_time_utility` gains over static HELIOS on 2023.

### Known limitations & non-claims
- **Synthetic jobs:** Job queues are synthetic arrival-straddling schedules (`core/benchmarks/jobs_generator.py`), not real spacecraft telemetry.
- **Truth is a model:** Ground truth is a 24 h post-IPS degradation mask (`core/benchmarks/truth.py`) plus geometry occlusion/moratoria.
- **Shared disturbance-duration assumption:** Planner and truth mask both use `disturbance_duration_h = 24h` by default; cross-matrix sensitivity `{12, 24, 36}h` is reported explicitly.
- **In-sample calibration on 2022–2023:** `priors-v1.1` (`config/dbm_priors_v1_1.json`) was fit/inflated on 2022–2023 TRAIN; 2024 is the only out-of-sample test year.
- **No demonstrated critical-command safety gain:** Paired `HELIOS - Naive` critical-command exposure is statistically indistinguishable from zero (`+0.029h` in 2022, `0.000h` in 2023).
- **DONKI publication lag removes most upstream observations in `published` mode:** In real-time `published` mode (`IPS.submission_time <= as_of`), most STEREO-A shocks are published days after Earth arrival.
