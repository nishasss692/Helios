# HELIOS — Heliocentric Ensembles, Link-Risk & Intelligent Operations Scheduler

[![CI Test Suite](https://github.com/nishasss692/Helios/actions/workflows/ci.yml/badge.svg)](https://github.com/nishasss692/Helios/actions)
[![Python 3.11+](https://img.shields.io/badge/Python-3.11%20%7C%203.12%20%7C%203.13-blue.svg?style=flat&logo=python)](https://www.python.org/)
[![React 18](https://img.shields.io/badge/React-18.3-61dafb.svg?style=flat&logo=react)](https://react.dev/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110+-009688.svg?style=flat&logo=fastapi)](https://fastapi.tiangolo.com/)
[![Pydantic v2](https://img.shields.io/badge/Pydantic-v2.6+-green.svg)](https://docs.pydantic.dev/)
[![SQLite & DynamoDB](https://img.shields.io/badge/Storage-SQLite%20%7C%20DynamoDB-336791.svg?style=flat&logo=amazon-dynamodb)](https://aws.amazon.com/dynamodb/)
[![Vite 5](https://img.shields.io/badge/Vite-5.4-646cff.svg?style=flat&logo=vite)](https://vitejs.dev/)
[![Vitest](https://img.shields.io/badge/Vitest-7%20Tests%20Passing-green.svg?style=flat&logo=vitest)](https://vitest.dev/)
[![Pytest](https://img.shields.io/badge/Pytest-129%20Tests%20Passing-brightgreen.svg?style=flat&logo=pytest)](https://pytest.org/)
[![License: Research Prototype](https://img.shields.io/badge/License-Research%20Prototype-lightgrey.svg)]()

> **HELIOS** (*Heliocentric Ensembles, Link-Risk & Intelligent Operations Scheduler*) is a 3D solar-storm digital twin and mission operations scheduling platform for the Sun–Earth–Mars system. It propagates 5,000-member coronal mass ejection (CME) drag-based ensembles, assimilates upstream interplanetary shock (IPS) observations, fuses arrival probabilities with orbital geometry into hourly link risk, and orchestrates a **verified agent crew** with cryptographic tool-call provenance and human-in-the-loop approval.

---

## Table of Contents
1. [Platform Overview & Core Invariants](#1-platform-overview--core-invariants)
2. [Operator Interface & 60-Second Demo](#2-operator-interface--60-second-demo)
   - [Five-View Mission Control Architecture](#five-view-mission-control-architecture)
   - [60-Second Demo Walkthrough](#60-second-demo-walkthrough)
3. [Physics, Risk & Verified Agent Architecture](#3-physics-risk--verified-agent-architecture)
   - [End-to-End Pipeline & State Machine](#end-to-end-pipeline--state-machine)
   - [Governance, Provenance & Safety Rules](#governance-provenance--safety-rules)
4. [Technology Stack](#4-technology-stack)
5. [Repository Structure](#5-repository-structure)
6. [Local Development, Docker & Quickstart](#6-local-development-docker--quickstart)
   - [Prerequisites](#prerequisites)
   - [Step 1: Backend Setup](#step-1-backend-setup)
   - [Step 2: Frontend Setup](#step-2-frontend-setup)
   - [Step 3: Docker Containers (Backend + Frontend)](#step-3-docker-containers-backend--frontend)
   - [Step 4: Environment Variables](#step-4-environment-variables)
   - [Step 5: AWS Deployment Guides (Optional)](#step-5-aws-deployment-guides-optional)
7. [Running the Test Suites & Validation Results](#7-running-the-test-suites--validation-results)
8. [Operational Disclaimer & Known Limitations](#8-operational-disclaimer--known-limitations)
9. [Citation & License](#9-citation--license)

---

## 1. Platform Overview & Core Invariants

Deep-space missions between Earth and Mars face two coupled communication hazards: **solar conjunctions / line-of-sight occultation** and **coronal mass ejection (CME) shock arrivals** that degrade link margins. Static schedules miss upstream warning signals (such as STEREO-A shock detections), while unverified LLM planners risk hallucinating arrival times or bypassing safety constraints.

**HELIOS** enforces four non-negotiable engineering invariants:
- **Physics First, LLM Second**: Agents under `server/agents/` contain zero orbital mechanics, risk, or scheduling math. They invoke audited tools, and every numeral in an operator brief is bound via `{{tc_id.result.path}}` to a stored `tool_call` output.
- **`as_of` Everywhere (No Hindsight)**: Every ingestion, physics, scheduling, and API query ignores events or analyses published after `as_of`. Test/holdout splits (`2024+` in [config/splits.json](config/splits.json)) are blocked by default (`HTTP 403`).
- **Offline & Deterministic by Default**: Tests, CI, and Day-1 demos run from `data/snapshots/` and recorded LLM fixtures with sockets blocked and zero LLM API keys required.
- **Human-Only Approval**: Agents have no `approve` tool and never see `HELIOS_APPROVER_TOKEN`. Plans carrying unavoidable Red Team risks require explicit `acknowledged_risk_ids` at approval time (`HTTP 422` otherwise).

---

## 2. Operator Interface & 60-Second Demo

### Five-View Mission Control Architecture
Built with an obsidian dot-grid mission-control layout, left sidebar navigation, always-visible safety/clock banner, and full keyboard accessibility:

1. **Twin (`TwinView`)**: Interactive 3D WebGL (`@react-three/fiber` + Three.js) and automatic 2D SVG fallback showing the Sun with corona halo, Earth & Moon, Mars, ecliptic ephemeris trails, `p05`/`p50`/`p95` CME uncertainty cones + spherical shock cap, ~500 instanced ensemble points, risk-coloured Earth–Mars link (dashed when occluded), `compressed`/`linear` distance scaling, and `Prior` vs `Posterior` toggle.
2. **Timeline (`TimelineView`)**: Debounced replay clock scrubber (`POST /replay/{id}/seek`), hourly risk heatmaps (`earth-demo`, `mars-demo`) with conjunction shading, scheduled job bars, ensemble arrival quantiles, and an `as_of`-guarded **Reveal truth (hindsight)** toggle that flags future shocks as `[HINDSIGHT — AFTER CLOCK]`.
3. **Agent Console (`AgentConsoleView`)**: Triggers/polls agent runs (`POST /runs`, `GET /runs/{id}/events`), displays the 16-event execution trace, Red Team scenario matrix (`AVOIDABLE` vs `UNAVOIDABLE` + resilience check), Verifier status, and the **Operator Brief** where every highlighted value opens a **Tool Call Provenance Drawer** (`GET /tool_calls/{id}`).
4. **Plan & Approval (`PlanApprovalView`)**: Displays scheduled job windows, structured diff against the prior plan, unavoidable `accepted_risks` with required acknowledgement checkboxes, an in-memory-only approver token input (never stored in `localStorage` or the URL), and Approve/Reject controls.
5. **Results (`ResultsView`)**: Serves `GET /results` read-only (`docs/results/`), reporting 2022–2023 validation metrics and explicit limitations.

### 60-Second Demo Walkthrough

![HELIOS Heliocentric Twin](docs/figures/ui-twin-webgl-desktop.png)

1. **0–15 s (`Twin`)**: Open the app in demo mode (`VITE_DEMO_MODE=1`) at `2023-11-23T19:00:00Z`. Note the always-visible banner (`Synthetic jobs. Heuristic risk weights. Mode: latency`), Sun–Earth–Mars geometry, CME `p05`/`p50`/`p95` cones, ~500 instanced points, and Earth–Mars link. Toggle `Distance scale: compressed` ↔ `linear` and `Renderer: 3D WebGL` ↔ `2D SVG`.
2. **15–30 s (`Timeline`)**: Switch to **Timeline** and click `2023-11-25T06:30Z (STEREO-A Latency)` (or drag the scrubber). Verify the real Earth shock (`2023-11-25T07:59Z`) stays hidden before the clock; check **Reveal truth (hindsight)** to see it flagged as `[HINDSIGHT — AFTER CLOCK]`.
3. **30–45 s (`Agent Console`)**: Switch to **Agent Console** to inspect the 16-event trace (`Trigger -> Watcher -> Forecaster -> Planner <-> RedTeam/Verifier -> Briefer -> Escalation`), the Red Team `AVOIDABLE` classification on `disturbance_36h`, and click any highlighted value in the **Operator Brief** to open the **Tool Call Drawer**.
4. **45–60 s (`Plan & Approval` & `Results`)**: Switch to **Plan & Approval** to review the plan diff (`plan_1fa5ef8a13f0405b vs plan_a0656fc415ea07fb`) and the `"Agents cannot approve plans"` governance note, then finish on **Results** for the 2022–2023 validation summary.

Visual QA screenshots and fixed layout issues are documented in [docs/figures/README.md](docs/figures/README.md).

---

## 3. Physics, Risk & Verified Agent Architecture

### End-to-End Pipeline & State Machine

```mermaid
flowchart TD
    subgraph Input["1. Data & Ephemeris (as_of Guarded)"]
        D["NASA DONKI Snapshots\n(data/snapshots/)"]
        E["JPL DE440s Ephemeris\n(de440s.bsp)"]
    end

    subgraph Core["2. Deterministic Physics & Scheduling Core (core/)"]
        P["DBM 5,000-Member Ensemble\n& Bayesian Shock Assimilation"]
        G["Skyfield Geometry\n(SEP Angle, Light Time, Occultation)"]
        R["Hourly Link-Risk Fusion\n(r_total, p_geom, p_los_cme, p_local, p_ground)"]
        S["Risk-Aware Job Scheduler\n(Critical, Science, Telemetry)"]
    end

    subgraph API["3. Audited FastAPI Tool Layer & Persistence (server/)"]
        T["@audited_tool Endpoints\n(tool_call_id, output_hash, 2024+ Guard)"]
        DB["HeliosRepository\n(SQLite | DynamoDB 1 RCU/1 WCU + S3 .npz)"]
    end

    subgraph Crew["4. Bounded Agent Crew (server/agents/)"]
        A1["Trigger → Watcher → Forecaster"]
        A2["Planner ↔ RedTeam / Verifier (max 3 loops)"]
        A3["Briefer (Provenance-Checked Tokens Only)"]
        A4["Escalation: needs_human | awaiting_approval"]
    end

    D --> P --> R --> S
    E --> G --> R
    S --> T --> DB
    T <--> A1 --> A2 --> A3 --> A4
    A4 -->|"Human Bearer Token + acknowledged_risk_ids"| DB
```

### Governance, Provenance & Safety Rules
- **Frozen Contracts (`0.1.1`)**: All shared Pydantic v2 schemas live in [core/contracts/](core/contracts/) and are documented in [docs/CONTRACTS.md](docs/CONTRACTS.md).
- **Avoidable vs. Unavoidable Red Team Gate**: Red Team evaluates 5 storm scenarios (`early_arrival`, `earliest_ensemble_member`, `faster_cme_20pct`, `no_observation`, `disturbance_36h`) plus 1 non-gating resilience check (`station_outage_busiest_window`). After up to 3 revision loops, any `AVOIDABLE` failure escalates to `needs_human`; only `UNAVOIDABLE` failures proceed to `awaiting_approval` with `accepted_risks` and whole-hour deadline extension options (up to 48 h).
- **Provenance Guard ([provenance.py](server/agents/provenance.py))**: Any brief containing an unbound numeral outside `{{tc_id.result.path}}` tokens is rejected and retried (up to 3x), falling back to a deterministic bound template.
- **Prompt-Injection Isolation**: External DONKI text is wrapped in `QUOTED_DATA` blocks and LLM responses are schema-constrained to enumerated choices.

Further design details: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) · [docs/ASSUMPTIONS.md](docs/ASSUMPTIONS.md)

---

## 4. Technology Stack

| Layer | Technologies |
|---|---|
| **Frontend Framework** | React 18.3, TypeScript (strict), Vite 5.4 |
| **3D & Visualization** | Three.js 0.164, `@react-three/fiber` 8.16, `@react-three/drei` 9.105, 2D SVG fallback |
| **Frontend Testing** | Vitest 2.1, `@testing-library/react` 16.0, jsdom, Playwright |
| **Backend Framework** | FastAPI 0.110+, Uvicorn, Pydantic v2.6+ |
| **Persistence & Artifacts** | SQLite, AWS DynamoDB (`boto3` / `moto`), S3 `.npz` artifact store |
| **Physics & Optimization** | NumPy, SciPy, Pandas, Skyfield (`de440s.bsp`), OR-Tools (optional) |
| **Deployment & Containers** | Docker, Docker Compose, Nginx, AWS SAM (Lambda Container + HTTP API) |
| **CI / CD Automation** | GitHub Actions (`ubuntu-latest`, Python 3.12, Node.js 20, Ruff + Pytest + Vite + Vitest) |

---

## 5. Repository Structure

```text
Helios-1/
├── .github/workflows/ci.yml      # GitHub Actions CI (Ruff, Pytest, Vite build, Vitest)
├── core/
│   ├── contracts/                # Frozen Pydantic v2 schemas (CONTRACT_VERSION 0.1.1)
│   ├── ingestion/                # DONKI snapshot builder, loader, as_of & split guard
│   ├── physics/                  # DBM solver, 5,000-member ensembles, assimilation, Skyfield geometry
│   ├── risk_scheduler/           # Hourly link-risk fusion & risk-aware job scheduler
│   └── benchmarks/               # 2022–2023 TRAIN backtests, ablations, baselines
├── server/
│   ├── api/                      # FastAPI endpoints, ToolRegistry, S3/local artifacts, async worker
│   ├── db/                       # HeliosRepository (SQLite & DynamoDB), write-once audit tables
│   └── agents/                   # Crew state machine, RecordedLLM/RuleLLM, provenance checker
├── frontend/
│   ├── src/
│   │   ├── components/           # TwinView, TimelineView, AgentConsoleView, PlanApprovalView, ResultsView
│   │   ├── lib/                  # API/demo data client & pure display helpers + Vitest unit tests
│   │   ├── styles.css            # Obsidian/solar-amber mission-control design system
│   │   └── App.tsx               # Sidebar shell, safety banner, accessible tab router
│   ├── e2e/                      # Playwright VITE_DEMO_MODE=1 e2e suite & screenshot capture
│   ├── public/demo-data/         # Exported offline Day-1 replay JSON bundle
│   ├── Dockerfile                # Multi-stage Node 20 -> Nginx static/proxy container
│   └── nginx.conf                # Nginx reverse proxy (/api -> backend:8000)
├── config/                       # Splits, DBM priors, risk weights, Red Team scenarios, protocols
├── scripts/                      # Snapshot builder, benchmark runners, Day-1 demos, demo exporter
├── deploy/
│   ├── template.yaml             # AWS SAM stack (Lambda container, HTTP API, DynamoDB 1 RCU/1 WCU, S3)
│   ├── Dockerfile                # AWS Lambda container image with de440s.bsp & 2024 guard
│   ├── README.md                 # AWS SAM deploy & teardown guide
│   └── frontend/README.md        # Static S3 + CloudFront hosting guide (VITE_DEMO_MODE=1)
├── tests/                        # Unit, API (SQLite + moto), benchmark, and golden agent tests
├── Dockerfile.backend            # FastAPI/Uvicorn backend container with build-time 2024 guard
├── docker-compose.yml            # Local full-stack orchestration (backend :8000 + frontend :5173)
├── pyproject.toml                # Python package, dev dependencies (pytest, ruff, moto), tool config
└── README.md                     # Platform documentation
```

---

## 6. Local Development, Docker & Quickstart

### Prerequisites
- **Python**: 3.11+ (tested on 3.11–3.13)
- **Node.js**: 20.x+ (for `frontend/`)
- **Docker** (optional, for containerized full-stack run)
- **Git**

---

### Step 1: Backend Setup

1. **Clone the repository:**
   ```bash
   git clone https://github.com/nishasss692/Helios.git
   cd Helios
   ```

2. **Create and activate a virtual environment:**
   ```powershell
   # Windows (PowerShell)
   python -m venv .venv
   .\.venv\Scripts\Activate.ps1

   # Linux / macOS
   python3 -m venv .venv
   source .venv/bin/activate
   ```

3. **Install dependencies and launch FastAPI:**
   ```powershell
   pip install -e ".[dev]"          # add ,solver for OR-Tools
   Copy-Item .env.example .env      # cp .env.example .env on Linux/macOS

   $env:HELIOS_SNAPSHOT_DIR="data/snapshots/day1"
   $env:HELIOS_SNAPSHOT_FILENAME="day1_fixture.json"
   python -m uvicorn server.api.main:app --host 127.0.0.1 --port 8000 --reload
   ```
   Interactive API docs: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)

---

### Step 2: Frontend Setup

```powershell
cd frontend
npm ci

# Live dev server on :5173 (proxies /api -> http://localhost:8000)
npm run dev

# Or build static demo bundle (no backend required)
$env:VITE_DEMO_MODE = "1"
npm run build
```

---

### Step 3: Docker Containers (Backend + Frontend)

```powershell
# Build and start backend (:8000) and nginx frontend (:5173, proxying /api -> backend:8000)
docker compose up --build
```
- Backend image ([Dockerfile.backend](Dockerfile.backend)): Installs HELIOS, fetches `de440s.bsp`, runs `deploy/check_no_2024.py` at build time, and exposes `:8000`.
- Frontend image ([frontend/Dockerfile](frontend/Dockerfile)): Builds Vite bundle and serves via `nginx:alpine` with [frontend/nginx.conf](frontend/nginx.conf).

---

### Step 4: Environment Variables

| Variable | Default | Description |
|---|---|---|
| `HELIOS_DB_BACKEND` | `sqlite` | Persistence backend (`sqlite` or `dynamodb`) |
| `HELIOS_SQLITE_PATH` | `data/helios.sqlite` | SQLite database file path |
| `HELIOS_APPROVER_TOKEN` | *(unset)* | Required Bearer/`X-Approver-Token` secret for `/approve` & `/reject` (`503` if unset) |
| `HELIOS_RUN_WORKER` | `thread` | Async run executor (`thread` for local, `lambda` for AWS) |
| `HELIOS_ARTIFACTS_BUCKET` | *(unset)* | Optional S3 bucket for ensemble `.npz` artifacts (local dir if unset) |
| `HELIOS_ALLOW_NON_TRAIN` | *(unset)* | Set to `1` only to lift the `config/splits.json` 2024 guard |
| `VITE_DEMO_MODE` | *(unset)* | Set to `1` in `frontend/` to serve static `public/demo-data/*.json` |

---

### Step 5: AWS Deployment Guides (Optional)
- **Backend (AWS SAM + Lambda + DynamoDB + S3):** [deploy/README.md](deploy/README.md)
- **Frontend (Static S3 + CloudFront):** [deploy/frontend/README.md](deploy/frontend/README.md)

---

## 7. Running the Test Suites & Validation Results

### Backend Lint, Tests & Demos
```powershell
ruff check .
python -m pytest -q                              # 129 offline tests (sockets blocked)

# Offline Day-1 replay demos & static bundle export
python -m scripts.demo_api_replay
python -m scripts.demo_agent_run
python -m scripts.export_demo_data
```

### Frontend Unit, Smoke & E2E Tests
```powershell
cd frontend
npm test                                         # Vitest (7 tests: helpers + jsdom Day-1 smoke)
$env:VITE_DEMO_MODE = "1"; npm run build
npx playwright test                              # Playwright browser walkthrough
```

### Benchmark Validation Summary (2022–2023 TRAIN; Protocol v1.4)
- Under `benchmark-protocol-v1.4`, HELIOS improves `on_time_utility` over both Naive (`+37.43 [+3.0, +70.7]` in 2022; `+33.96 [+9.9, +57.4]` in 2023) and Rule-based (`m=3h`), capturing `51.1%` (2022) and `59.2%` (2023) of the Oracle–Naive gap on `hits + clean false alarms`.
- Replanning after STEREO-A shock assimilation (`latency` / `idealized` modes) yields additional paired `on_time_utility` gains over static HELIOS on 2023.

---

## 8. Operational Disclaimer & Known Limitations

> [!IMPORTANT]
> **RESEARCH PROTOTYPE NOTICE — NOT FOR FLIGHT OPERATIONS**
> 1. **No 2024 Test Result**: No 2024 test-split result exists unless `docs/results/final_2024.txt` is committed.
> 2. **Synthetic Job Queues**: Job schedules are synthetic arrival-straddling benchmarks (`core/benchmarks/jobs_generator.py`), not live spacecraft telemetry.
> 3. **Model-Based Truth & Shared Duration**: Ground truth is a 24 h post-IPS degradation mask (`core/benchmarks/truth.py`) plus geometry occlusion/moratoria; planner and truth share this 24 h default duration.
> 4. **In-Sample Calibration**: `priors-v1.1` (`config/dbm_priors_v1_1.json`) was fit/inflated on 2022–2023 TRAIN data.
> 5. **No Critical-Command Safety Gain Claimed**: Paired `HELIOS - Naive` critical-command exposure is statistically indistinguishable from zero (`+0.029h` in 2022, `0.000h` in 2023).
> 6. **DONKI Publication Lag**: In real-time `published` mode (`IPS.submission_time <= as_of`), most upstream STEREO-A observations are published days after Earth arrival.

---

## 9. Citation & License

Developed as a research and engineering prototype for uncertainty-aware space-weather operations and verified AI agent governance.

```bibtex
@misc{helios_space_weather_twin_2026,
  title={HELIOS: Heliocentric Ensembles, Link-Risk & Intelligent Operations Scheduler},
  author={HELIOS Contributors},
  year={2026},
  publisher={GitHub},
  howpublished={\url{https://github.com/nishasss692/Helios}}
}
```

Distributed as a **Research Prototype**. Operational spacecraft use without independent flight-dynamics qualification is prohibited.

