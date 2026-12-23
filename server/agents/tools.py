"""ToolRegistry protocol for agents (no physics, scheduling, or approval tools). OWNER: Person B."""
from __future__ import annotations

from typing import Any, Protocol


class ToolRegistry(Protocol):
    """In-process tool interface wrapping API service calls and logging tool_call rows."""

    def list_cmes(
        self,
        as_of: str,
        obs_mode: str = "published",
        obs_latency_h: float = 2.0,
    ) -> dict[str, Any]: ...

    def create_ensemble(
        self,
        cme_id: str,
        target: str,
        as_of: str,
        n: int = 5000,
        seed: int = 0,
        priors_version: str = "priors-v1.1",
    ) -> dict[str, Any]: ...

    def assimilate_ensemble(
        self,
        ensemble_id: str,
        observation_ips_id: str,
        obs_mode: str,
        obs_latency_h: float,
        as_of: str,
        seed: int = 0,
    ) -> dict[str, Any]: ...

    def compute_risk(
        self,
        mission: str,
        ensemble_ids: list[str],
        start: str,
        end: str,
        as_of: str,
        disturbance_duration_h: float = 24.0,
        margin_h: float = 0.0,
    ) -> dict[str, Any]: ...

    def create_plan(
        self,
        queue: dict[str, Any],
        ensemble_ids: list[str],
        as_of: str,
        risk_aversion: float = 0.25,
        seed: int = 0,
        frozen_plan_id: str | None = None,
        disturbance_duration_h: float = 24.0,
        margin_h: float = 0.0,
    ) -> dict[str, Any]: ...

    def diff_plans(self, plan_id: str, against: str) -> dict[str, Any]: ...

    def check_constraints(
        self,
        plan_id: str,
        queue: dict[str, Any],
        as_of: str,
        frozen_plan_id: str | None = None,
    ) -> dict[str, Any]: ...

    def evaluate_plan(
        self,
        plan_id: str,
        ensemble_ids: list[str],
        as_of: str,
        queue: dict[str, Any] | None = None,
        frozen_plan_id: str | None = None,
        extension_cap_h: int = 48,
    ) -> dict[str, Any]: ...

    def attach_accepted_risks(
        self,
        plan_id: str,
        accepted_risks: list[dict[str, Any]],
    ) -> dict[str, Any]: ...
