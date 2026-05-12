from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class InstanceContext:
    """Instance-scoped context placeholder for runtime isolation."""

    instance_id: str
    trace_id: str | None = None
    metadata: dict = field(default_factory=dict)
