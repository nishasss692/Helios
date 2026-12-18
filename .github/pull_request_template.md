## What & why

## Checklist
- [ ] Works in offline snapshot mode (no live NASA/NOAA calls, no LLM key needed for tests)
- [ ] Every physics/scheduler/data call honours `as_of` (no hindsight leakage)
- [ ] No physics, risk or schedule maths added to `server/agents/` (agents only call tools)
- [ ] If `core/contracts/` changed: CONTRACT_VERSION bumped, docs/CONTRACTS.md updated, fixtures regenerated, **both** people reviewed
- [ ] Heuristic constants are labelled and listed in docs/ASSUMPTIONS.md
- [ ] Tests added/updated; `make test` and `make lint` pass
