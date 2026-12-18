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
cd frontend && npm install && npm run dev   # UI on :5173, proxies /api -> :8000
```

## What already works in this scaffold
- Pydantic contracts for all 5 shared interfaces (`core/contracts/`) with validation + round-trip tests
- Vectorised drag-based model with closed form + bisection arrival solver, validated against an independent numerical integrator
- Importance reweighting, ESS, systematic resampling (`core/physics/assimilation.py`)
- Provenance guard that rejects unbound numbers in agent briefs (`server/agents/provenance.py`)
- Network-blocking test fixture that enforces the offline rule
- CI (ruff + pytest + frontend build), PR template, CODEOWNERS

## What is intentionally NOT here
Real data. Build it with `make snapshot` (Person A). Nothing in `data/snapshots/` should ever be hand-invented.

Product spec: keep the PRD in `docs/` (export the PRD doc as PDF to `docs/HELIOS_PRD.pdf`).
