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

## Agent flow (deterministic state machine)
Trigger -> Watcher -> Forecaster -> Planner -> Red Team -> Verifier -> Briefer -> Human approval -> Commit.
Max 3 Planner<->Verifier loops, then escalate. Agents cannot commit plans; only an authenticated approval can.

## Tool API (FastAPI)
`GET /events` · `GET /geometry` · `POST /ensembles` · `POST /ensembles/{id}/assimilate` · `GET /risk` · `POST /plans` ·
`GET /plans/{id}` · `GET /plans/{id}/diff` · `POST /plans/{id}/approve|reject` · `POST /runs` · `GET /runs/{id}/stream` (SSE) ·
`GET /runs/{id}` · `POST /replay` · `POST /benchmarks` · `GET /benchmarks/{id}` · `GET|PUT /config`.
Every call: takes `as_of`, returns `tool_call_id`, logs inputs/outputs/duration to the append-only audit log.

## Provenance
Briefer writes `{{tc_0142.arrival.p50}}`-style tokens, never raw numbers. `server/agents/provenance.py` rejects unbound numerals and
renders tokens from stored tool outputs.

## Performance targets
5,000-member ensemble < 300 ms (currently ~5 ms in the reference DBM) · full agent run < 90 s · demo fully offline.
