"""Mission-to-target-body mapping for orbital geometry and risk calculations. OWNER: Person A."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class MissionTarget:
    mission_id: str
    target_body: str
    display_name: str


DEFAULT_MISSIONS: dict[str, MissionTarget] = {
    "mars-demo": MissionTarget(mission_id="mars-demo", target_body="mars", display_name="Mars"),
    "earth-demo": MissionTarget(mission_id="earth-demo", target_body="earth", display_name="Earth"),
    "moon-demo": MissionTarget(mission_id="moon-demo", target_body="moon", display_name="Moon"),
}


def resolve_target_body(mission_id: str, missions: dict[str, MissionTarget] | None = None) -> str:
    """Resolve a ``mission_id`` to a canonical body name (e.g. ``'mars-demo' -> 'mars'``)."""
    registry = missions or DEFAULT_MISSIONS
    if mission_id in registry:
        return registry[mission_id].target_body
    normalized = mission_id.strip().lower()
    if normalized in {"sun", "earth", "moon", "mars"}:
        return normalized
    raise KeyError(f"Unknown mission_id {mission_id!r}; known missions: {sorted(registry)}")
