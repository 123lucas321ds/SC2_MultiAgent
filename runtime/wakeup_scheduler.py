from __future__ import annotations

from dataclasses import dataclass


@dataclass
class WakeupEvent:
    instance_id: str
    wakeup_cycle: int
    reason: str


class WakeupScheduler:
    """Placeholder scheduler used by future verification/wakeup flows."""

    def __init__(self) -> None:
        self._events: list[WakeupEvent] = []

    def add(self, event: WakeupEvent) -> None:
        self._events.append(event)

    def pop_due(self, current_cycle: int) -> list[WakeupEvent]:
        due = [event for event in self._events if event.wakeup_cycle <= current_cycle]
        self._events = [event for event in self._events if event.wakeup_cycle > current_cycle]
        return due
