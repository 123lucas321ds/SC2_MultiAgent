from __future__ import annotations

from dataclasses import dataclass


@dataclass
class CycleBarrier:
    """Simple barrier marker for phased orchestration."""

    phase: str
    cycle: int
    ready: bool = False

    def mark_ready(self) -> None:
        self.ready = True
