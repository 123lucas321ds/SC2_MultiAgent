from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from state.task_board import Proposal


class ConflictType(str, Enum):
    RESOURCE = "resource"
    TIME = "time"
    SLOT = "slot"
    UNIT_CONTROL = "unit_control"
    POSITION = "position"
    RESERVATION = "reservation"


@dataclass(frozen=True)
class Conflict:
    conflict_type: ConflictType
    proposal_ids: tuple[str, ...]
    task_ids: tuple[str, ...]
    message: str
    details: dict = field(default_factory=dict)


class ConflictDetector:
    """Detect conflicts across proposals in same instance."""

    def detect(
        self,
        proposals: list[Proposal],
        resource_budget: dict[str, int] | None = None,
    ) -> list[Conflict]:
        conflicts: list[Conflict] = []

        if resource_budget is not None and proposals:
            total = _sum_resource_cost(proposals)
            if total["minerals"] > int(resource_budget.get("minerals", 0)) or total["vespene"] > int(
                resource_budget.get("vespene", 0)
            ):
                conflicts.append(
                    Conflict(
                        conflict_type=ConflictType.RESOURCE,
                        proposal_ids=tuple(item.proposal_id for item in proposals),
                        task_ids=tuple(item.task_id for item in proposals),
                        message="resource budget exceeded by aggregate proposals",
                        details={
                            "total": total,
                            "budget": dict(resource_budget),
                        },
                    )
                )

        for idx in range(len(proposals)):
            left = proposals[idx]
            for jdx in range(idx + 1, len(proposals)):
                right = proposals[jdx]
                conflicts.extend(self._pairwise_conflicts(left, right))
        return conflicts

    def _pairwise_conflicts(self, left: Proposal, right: Proposal) -> list[Conflict]:
        pair_conflicts: list[Conflict] = []
        slot_overlap = left.slot_locks.intersection(right.slot_locks)
        if slot_overlap:
            pair_conflicts.append(
                Conflict(
                    conflict_type=ConflictType.SLOT,
                    proposal_ids=(left.proposal_id, right.proposal_id),
                    task_ids=(left.task_id, right.task_id),
                    message=f"slot lock overlap: {sorted(slot_overlap)}",
                    details={"slot_locks": sorted(slot_overlap)},
                )
            )

        unit_overlap = left.unit_locks.intersection(right.unit_locks)
        if unit_overlap:
            pair_conflicts.append(
                Conflict(
                    conflict_type=ConflictType.UNIT_CONTROL,
                    proposal_ids=(left.proposal_id, right.proposal_id),
                    task_ids=(left.task_id, right.task_id),
                    message=f"unit lease overlap: {sorted(unit_overlap)}",
                    details={"unit_locks": sorted(unit_overlap)},
                )
            )

        position_overlap = left.position_locks.intersection(right.position_locks)
        if position_overlap:
            pair_conflicts.append(
                Conflict(
                    conflict_type=ConflictType.POSITION,
                    proposal_ids=(left.proposal_id, right.proposal_id),
                    task_ids=(left.task_id, right.task_id),
                    message=f"position lock overlap: {sorted(position_overlap)}",
                    details={"position_locks": sorted(position_overlap)},
                )
            )

        if _has_time_overlap(left, right):
            pair_conflicts.append(
                Conflict(
                    conflict_type=ConflictType.TIME,
                    proposal_ids=(left.proposal_id, right.proposal_id),
                    task_ids=(left.task_id, right.task_id),
                    message="proposal action windows overlap with same must_do tool",
                    details={},
                )
            )

        return pair_conflicts


def _sum_resource_cost(proposals: list[Proposal]) -> dict[str, int]:
    total = {"minerals": 0, "vespene": 0}
    for proposal in proposals:
        cost = proposal.resource_cost
        total["minerals"] += int(cost.get("minerals", 0))
        total["vespene"] += int(cost.get("vespene", 0))
    return total


def _has_time_overlap(left: Proposal, right: Proposal) -> bool:
    for left_action in left.actions:
        for right_action in right.actions:
            if not left_action.must_do or not right_action.must_do:
                continue
            if left_action.tool_name != right_action.tool_name:
                continue
            if _interval_overlap(left_action.eta_start, left_action.eta_end, right_action.eta_start, right_action.eta_end):
                return True
    return False


def _interval_overlap(start_a: int, end_a: int, start_b: int, end_b: int) -> bool:
    return max(start_a, start_b) < min(end_a, end_b)
