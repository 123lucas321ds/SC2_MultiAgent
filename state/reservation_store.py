from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Reservation:
    reservation_id: str
    instance_id: str
    task_id: str
    resource_budget: dict[str, int] = field(default_factory=dict)
    unit_leases: tuple[str, ...] = field(default_factory=tuple)
    slot_locks: tuple[str, ...] = field(default_factory=tuple)
    position_locks: tuple[str, ...] = field(default_factory=tuple)
    ttl_cycles: int = 1
    created_cycle: int = 0

    def expired(self, current_cycle: int) -> bool:
        return current_cycle >= self.created_cycle + self.ttl_cycles


class ReservationStore:
    """Instance-scoped reservation/lease store for execution gating."""

    def __init__(self) -> None:
        self._active: dict[str, Reservation] = {}

    def cleanup_expired(self, current_cycle: int) -> None:
        expired = [rid for rid, item in self._active.items() if item.expired(current_cycle)]
        for rid in expired:
            self._active.pop(rid, None)

    def list_active(self, instance_id: str, current_cycle: int) -> list[Reservation]:
        self.cleanup_expired(current_cycle)
        items = [item for item in self._active.values() if item.instance_id == instance_id]
        return sorted(items, key=lambda item: item.reservation_id)

    def try_reserve(self, reservation: Reservation, current_cycle: int) -> tuple[bool, str | None]:
        self.cleanup_expired(current_cycle)
        conflicts = self._find_conflicts(reservation, current_cycle)
        if conflicts:
            return False, "; ".join(conflicts)
        self._active[reservation.reservation_id] = reservation
        return True, None

    def release(self, reservation_id: str) -> None:
        self._active.pop(reservation_id, None)

    def _find_conflicts(self, reservation: Reservation, current_cycle: int) -> list[str]:
        conflicts: list[str] = []
        for item in self.list_active(reservation.instance_id, current_cycle):
            slot_overlap = set(item.slot_locks).intersection(reservation.slot_locks)
            if slot_overlap:
                conflicts.append(
                    f"slot_locks conflict with {item.reservation_id}: {sorted(slot_overlap)}"
                )
            unit_overlap = set(item.unit_leases).intersection(reservation.unit_leases)
            if unit_overlap:
                conflicts.append(
                    f"unit_leases conflict with {item.reservation_id}: {sorted(unit_overlap)}"
                )
            position_overlap = set(item.position_locks).intersection(reservation.position_locks)
            if position_overlap:
                conflicts.append(
                    f"position_locks conflict with {item.reservation_id}: {sorted(position_overlap)}"
                )
        return conflicts
