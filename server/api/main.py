"""FastAPI tool layer. OWNER: Person B.

Every endpoint takes `as_of` where relevant and logs a tool_call (id, inputs, outputs, duration_ms)
to the append-only audit log. See docs/ARCHITECTURE.md for the full endpoint list.
"""
from fastapi import FastAPI

from core.contracts.common import CONTRACT_VERSION

app = FastAPI(title="HELIOS Tool API", version="0.1.0")


@app.get("/health")
def health() -> dict:
    return {"status": "ok", "contract_version": CONTRACT_VERSION}


# TODO(Person B): /events /geometry /ensembles /ensembles/{id}/assimilate /risk /plans
# /plans/{id}/diff /plans/{id}/approve /plans/{id}/reject /runs /runs/{id}/stream /replay
# /benchmarks /config
