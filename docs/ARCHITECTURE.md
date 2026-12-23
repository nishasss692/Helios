# Architecture

```
DONKI / NOAA / JPL ephemerides
        -> core/ingestion (raw store + normalise + snapshot)
        -> core/physics (geometry, DBM ensemble, assimilation)
        -> core/risk_scheduler (link-risk fusion R, scheduler)
        -> server/api (typed tool layer + audit log)  <->  server/agents (state machine)
        -> frontend (3D twin, timeline, trace, approval, benchmark)
```
`core/benchmarks` replays history through the same `core/` code with a simulation clock (`as_of`).

## Agent flow (deterministic state machine, `server/agents/crew.py`)
`Trigger -> Watcher -> Forecaster -> Planner -> RedTeam -> Verifier -> Briefer -> AwaitApproval`.
- Max `3` `Planner <-> RedTeam/Verifier` loops; then run ends with `status="needs_human"` and failure reasons.
- Agents never import `numpy`, `core.physics`, `core.risk_scheduler`, or `core.benchmarks`; they call `ToolRegistry` (`server/api/tool_registry.py`), which logs every call to `tool_call` and has **no** approve/reject tool.
- Runs end with plan `status="proposed"` and run `status="awaiting_approval"`.
- Trace endpoints: `POST /runs` (async), `GET /runs/{id}/events?after_seq=` (polling), `GET /runs/{id}/stream` (local SSE), `GET /runs/{id}` (returns `status`, `plan_id`, `rendered_brief`).

## Tool API (FastAPI, `server/api/main.py`)
All tool endpoints use `@audited_tool`, enforce UTC-aware `as_of` (or `X-Replay-Session`) with `config/splits.json` guard, and return `{tool_call_id, tool, as_of, config_version, result}`.

| Method & Path | Audited | Purpose |
|---|---|---|
| `GET /health` | No | Health check + `contract_version` |
| `GET /missions` | Yes | List `mars-demo`, `earth-demo`, `moon-demo` |
| `GET /cmes` | Yes | CMEs visible at `as_of` + latest analysis + ENLIL + shocks under `obs_mode` |
| `GET /geometry` | Yes | `GeometrySeries` (503 if `de440s.bsp` missing) |
| `POST /ensembles` | Yes | Run/cache DBM `EnsembleSummary` + `.npz` (local or S3) |
| `POST /ensembles/{id}/assimilate` | Yes | Shock assimilation (`409` with `usable_at` if before gate) |
| `GET /ensembles/{id}` | No | Read ensemble metadata |
| `GET /risk` | Yes | `RiskSeries` (`risk-v0`) from geometry + ensembles |
| `POST /plans` | Yes | Schedule plan (`proposed`) with optional `frozen_plan_id` replanning |
| `GET /plans/{id}` | No | Read plan + status events + approvals |
| `GET /plans/{id}/diff` | Yes | Per-job diff (`changed_jobs`, `added_jobs`, `removed_jobs`, `newly_infeasible`) |
| `POST /plans/{id}/approve\|reject` | Yes | Approval gate (`Authorization: Bearer` / `X-Approver-Token`) |
| `POST /runs` | Yes | Async run (`202`, `ThreadRunWorker` / `LambdaAsyncRunWorker`) |
| `GET /runs/{id}` | No | Read run status & progress |
| `POST /replay` | Yes | Create replay session `{start_clock, obs_mode, obs_latency_h}` |
| `GET /replay/{id}` | Yes | Read replay session |
| `POST /replay/{id}/step` | Yes | Advance replay clock by `{hours}` |
| `PUT /config/{name}` / `GET /config/{name}` | Yes / No | Versioned config store |
| `GET /tool_calls` | No | Audit log (supports `?plan_id=` full lineage) |

## Provenance
Briefer writes `{{tc_0142.arrival.p50}}`-style tokens, never raw numbers. `server/agents/provenance.py` rejects unbound numerals and
renders tokens from stored tool outputs.

## Performance targets
5,000-member ensemble < 300 ms (currently ~5 ms in the reference DBM) · full agent run < 90 s · demo fully offline.
