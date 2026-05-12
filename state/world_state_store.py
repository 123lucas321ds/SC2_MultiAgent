from __future__ import annotations

from state.snapshot import Snapshot


class WorldStateStore:
    """Placeholder world-state store with latest-snapshot semantics."""

    def __init__(self) -> None:
        self._latest_by_instance: dict[str, Snapshot] = {}

    def put(self, snapshot: Snapshot) -> None:
        self._latest_by_instance[snapshot.instance_id] = snapshot

    def get_latest(self, instance_id: str) -> Snapshot | None:
        return self._latest_by_instance.get(instance_id)
