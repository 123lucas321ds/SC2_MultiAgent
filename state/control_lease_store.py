from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class ControlLease:
    lease_id: str
    instance_id: str
    controller: str
    unit_tag: str
    expires_cycle: int


class ControlLeaseStore:
    """Placeholder store for unit-level control leases."""

    def __init__(self) -> None:
        self._leases: dict[str, ControlLease] = {}

    def put(self, lease: ControlLease) -> None:
        self._leases[lease.lease_id] = lease

    def list_instance(self, instance_id: str, current_cycle: int) -> list[ControlLease]:
        leases = [
            lease
            for lease in self._leases.values()
            if lease.instance_id == instance_id and lease.expires_cycle > current_cycle
        ]
        return sorted(leases, key=lambda item: item.lease_id)
