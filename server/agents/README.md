# server/agents  (Person B)
Deterministic state machine (NOT a free-form loop):
Trigger -> Watcher -> Forecaster -> Planner -> Red Team -> Verifier -> Briefer -> Human approval.
- LLM nodes: structured JSON output validated by Pydantic, low temperature, versioned prompts, bounded retries.
- Max 3 Planner<->Verifier loops, then escalate to the human.
- Agents NEVER compute physics: they call typed tools (server/api) that wrap core/.
- Feed text (DONKI notes etc.) is passed as quoted DATA, never as instructions.
- `provenance.py` is already implemented; `check_constraints` (moratoria, stations, bandwidth, loss ceilings) is pure Python and still TODO.
