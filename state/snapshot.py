from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Snapshot:
    """Immutable snapshot placeholder for consistent multi-agent reads."""

    instance_id: str
    cycle: int
    payload: dict = field(default_factory=dict)
