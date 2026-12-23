# HELIOS

A 3D digital twin of the Sun–Earth–Mars system that forecasts how coronal mass ejections (CMEs) and orbital geometry jointly affect spacecraft communications, schedules mission operations under uncertainty, and runs a **verified agent crew** with full tool-call provenance and human-in-the-loop approval.

**Core Principles**
1. **Physics first, LLM second.** Agents never compute orbital mechanics, risk, or schedules; they only invoke audited tools, and every numeral in an operator brief is bound to a stored `tool_call_id`.
2. **`as_of` everywhere.** Every ingestion, physics, scheduling, and API query filters out observations published after `as_of` (no hindsight).
3. **Offline & deterministic by default.** Tests, CI, and Day-1 demos run from `data/snapshots/` and recorded fixtures with no network calls and no LLM API keys.

---

## Architecture

HELIOS separates deterministic scientific/scheduling engines (`core/`), audited API & persistence (`server/`), bounded agent orchestration (`server/agents/`), and visualization (`frontend/`):

```text
  DONKI / Ephemeris (data/snapshots, de440s.bsp)
        │
        ▼
  core/ (Ingestion · DBM Ensemble & Assimilation · Geometry · Risk & Scheduler)
        │
        ▼
  server/api/ (FastAPI Tool Layer · @audited_tool · UTC as_of & Split Guard)
        ├──► server/db/ (SQLiteRepository | DynamoDBRepository · Write-once Audit)
        └──► server/agents/ (Trigger → Watcher → Forecaster → Planner ↔ RedTeam/Verifier → Briefer → AwaitApproval)
        │
        ▼
  frontend/ (React + Three.js Twin · Timeline · Agent Console · Plan & Approval · Results)
```

- **Agent Governance:** The crew is a deterministic state machine (max 3 `Planner ↔ RedTeam/Verifier` loops). Red Team classifies each failing `(job, storm scenario)` as `AVOIDABLE` (a passing window exists before deadline) or `UNAVOIDABLE` (no passing window exists; computes smallest whole-hour deadline extension up to 48 h). Any avoidable failure escalates to `needs_human`; only unavoidable failures proceed to `awaiting_approval` with `plan.accepted_risks`. Agents have no approve tool and never see `HELIOS_APPROVER_TOKEN`. Approving a plan with `accepted_risks` via `POST /plans/{id}/approve` requires `acknowledged_risk_ids` containing every accepted risk ID (HTTP `422` otherwise).
- **Further Documentation:** [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/CONTRACTS.md](docs/CONTRACTS.md) · [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)

---

## Repository Structure

```text
Helios-1/
├── core/
│   ├── contracts/          # Frozen Pydantic v2 schemas (CONTRACT_VERSION 0.1.1)
│   ├── ingestion/          # NASA DONKI snapshot loader & as_of split guard
│   ├── physics/            # Drag-Based Model (DBM), 5,000-member ensembles, assimilation, Skyfield geometry
│   ├── risk_scheduler/     # Hourly link-risk fusion & risk-aware job scheduler
│   └── benchmarks/         # Historical backtests (2022–2023 TRAIN), ablations, baselines
├── server/
│   ├── api/                # FastAPI tool layer, artifact storage (local/S3), async run workers
│   ├── db/                 # HeliosRepository (SQLite + DynamoDB), write-once audit tables
│   └── agents/             # Deterministic agent crew, ToolRegistry, provenance guard, LLM adapters
├── frontend/
│   ├── src/                # React + TypeScript + Three.js/R3F UI (5 views + 2D SVG fallback)
│   ├── e2e/                # Playwright VITE_DEMO_MODE=1 e2e test & screenshot capture
│   └── public/demo-data/   # Exported offline Day-1 replay JSON bundle
├── config/                 # Splits, DBM priors, risk weights, Red Team scenarios, benchmark protocols
├── scripts/                # Snapshot builder, benchmark runners, Day-1 API/agent demos, demo exporter
├── deploy/
│   ├── template.yaml       # AWS SAM backend stack (Lambda container, HTTP API, DynamoDB 1 RCU/1 WCU, S3)
│   └── frontend/README.md  # Static S3 + CloudFront hosting guide (VITE_DEMO_MODE=1)
├── tests/                  # Offline unit, API (SQLite + moto DynamoDB), benchmark, and golden agent tests
└── docs/                   # Architecture, contracts, assumptions, and UI/benchmark figures
```

---

## Setup & Instructions

### 1. Backend Environment & Offline Tests

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"          # add ,solver for OR-Tools
Copy-Item .env.example .env

ruff check .
python -m pytest -q              # offline; tests/conftest.py blocks sockets
```

### 2. Run API, Replay Demos, & Export Demo Bundle

```powershell
# Start FastAPI tool layer on :8000 (GET /health)
uvicorn server.api.main:app --reload --port 8000

# Offline Day-1 replay demos (2023-11-22 CME, synthetic job queue)
python -m scripts.demo_api_replay
python -m scripts.demo_agent_run

# Regenerate static frontend demo bundle (frontend/public/demo-data/*.json)
python -m scripts.export_demo_data
```

Example API call sequence (with `X-Replay-Session` header):
1. `POST /replay` `{"cme_id": "2023-11-22T21:36:00-CME-001", "start_clock": "2023-11-23T19:00:00Z", "obs_mode": "latency", "obs_latency_h": 2.0}`
2. `POST /ensembles` `{"cme_id": "2023-11-22T21:36:00-CME-001", "target": "earth"}`
3. `POST /plans` `{"queue": <JobQueueConstraints>, "ensemble_ids": ["<ens_id>"]}`
4. `POST /replay/{id}/seek` `{"clock": "2023-11-25T06:30:00Z"}` -> `POST /ensembles/{id}/assimilate` -> `POST /plans` (with `frozen_plan_id`) -> `GET /plans/{id}/diff?against=<prior_plan_id>` -> `GET /tool_calls?plan_id=<id>`

### 3. Frontend Development, Static Demo Build, & Tests

```powershell
cd frontend
npm ci

# Live dev server (proxies /api -> :8000)
npm run dev

# Static demo build (no backend required)
$env:VITE_DEMO_MODE = "1"
npm run build

# Unit + jsdom smoke tests, and Playwright e2e
npm test
npx playwright test
```

### 4. Deployment Guides (Optional)
- Backend (AWS SAM + Lambda + DynamoDB + S3): [deploy/README.md](deploy/README.md)
- Frontend static hosting (S3 + CloudFront): [deploy/frontend/README.md](deploy/frontend/README.md)

---

## Demo (60-Second Walkthrough)

![HELIOS Heliocentric Twin](docs/figures/ui-twin-webgl-desktop.png)

1. **0–15 s (`Twin`):** Open the app in demo mode (`VITE_DEMO_MODE=1`) at `2023-11-23T19:00:00Z`. Point out the always-visible banner (`Synthetic jobs. Heuristic risk weights. Mode: latency`), the Sun–Earth–Mars geometry, the CME `p05`/`p50`/`p95` uncertainty cone, ~500 ensemble points, and the Earth–Mars risk link. Toggle `Distance scale: compressed` ↔ `linear` and `Renderer: 3D WebGL` ↔ `2D SVG`.
2. **15–30 s (`Timeline`):** Switch to **Timeline** and click `2023-11-25T06:30Z (STEREO-A Latency)` (or drag the scrubber). Notice the real Earth shock (`2023-11-25T07:59Z`) remains hidden before the clock; check **Reveal truth (hindsight)** to see it flagged as `[HINDSIGHT — AFTER CLOCK]`.
3. **30–45 s (`Agent Console`):** Switch to **Agent Console**, inspect the 16-event trace (`Trigger -> Watcher -> Forecaster -> Planner <-> RedTeam/Verifier -> Briefer -> Escalation`), the Red Team `AVOIDABLE` classification on `disturbance_36h`, and click any highlighted value in the **Operator Brief** to open the **Tool Call Drawer** with its `tool_call_id` and `output_hash`.
4. **45–60 s (`Plan & Approval` & `Results`):** Switch to **Plan & Approval** to view the plan diff, required risk acknowledgements, and the `"Agents cannot approve plans"` governance note (approver token stays in memory only). Finish on **Results** to show the 2022–2023 validation summary and explicit limitations.

---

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
