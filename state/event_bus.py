from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Event:
    event_type: str
    payload: dict


class EventBus:
    """Minimal in-memory event bus placeholder."""

    def __init__(self) -> None:
        self._events: list[Event] = []

    def publish(self, event: Event) -> None:
        self._events.append(event)

    def drain(self) -> list[Event]:
        events = list(self._events)
        self._events.clear()
        return events
