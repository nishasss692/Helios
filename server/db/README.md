# server/db  (Person B)
SQLAlchemy models for: cme_event, cme_analysis, shock_event, ensemble, observation, mission, job,
risk_series, plan, run, tool_call, approval, config_version, benchmark_run/result.
Audit tables (tool_call, approval, run) are APPEND-ONLY. Raw external payloads are stored separately, never overwritten.
