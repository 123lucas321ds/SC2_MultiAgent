from __future__ import annotations

from dataclasses import dataclass, field

from state.task_board import Proposal

from .conflict_detector import Conflict


@dataclass(frozen=True)
class FeasibilitySolveResult:
    approved: tuple[Proposal, ...]
    rejected: tuple[Proposal, ...]
    constraints_by_task: dict[str, dict] = field(default_factory=dict)


class FeasibilitySolver:
    """
    Greedy feasibility solver:
    - Prefer higher priority / expected value proposals.
    - Reject proposals that conflict with already approved proposals.
    """

    def solve(
        self,
        proposals: list[Proposal],
        conflicts: list[Conflict],
        resource_budget: dict[str, int] | None = None,
    ) -> FeasibilitySolveResult:
        if not proposals:
            return FeasibilitySolveResult(approved=tuple(), rejected=tuple(), constraints_by_task={})

        conflict_pairs = _build_conflict_pairs(conflicts)
        ordered = sorted(proposals, key=lambda item: (-item.priority, -item.expected_value, item.proposal_id))

        approved: list[Proposal] = []
        rejected: list[Proposal] = []
        for proposal in ordered:
            blocked = any(_pair_key(proposal.proposal_id, keep.proposal_id) in conflict_pairs for keep in approved)
            if blocked:
                rejected.append(proposal)
                continue
            approved.append(proposal)

        constraints_by_task: dict[str, dict] = {}
        approved_slots = set().union(*(item.slot_locks for item in approved)) if approved else set()
        approved_units = set().union(*(item.unit_locks for item in approved)) if approved else set()
        approved_positions = set().union(*(item.position_locks for item in approved)) if approved else set()
        approved_cost = _sum_cost(approved)
        budget = resource_budget or {}
        remaining_minerals = int(budget.get("minerals", approved_cost["minerals"])) - approved_cost["minerals"]
        remaining_vespene = int(budget.get("vespene", approved_cost["vespene"])) - approved_cost["vespene"]

        for proposal in rejected:
            constraints_by_task[proposal.task_id] = {
                "max_minerals": max(0, remaining_minerals),
                "max_vespene": max(0, remaining_vespene),
                "forbidden_slot_locks": sorted(approved_slots),
                "forbidden_unit_locks": sorted(approved_units),
                "forbidden_position_locks": sorted(approved_positions),
            }

        return FeasibilitySolveResult(
            approved=tuple(approved),
            rejected=tuple(rejected),
            constraints_by_task=constraints_by_task,
        )


def _build_conflict_pairs(conflicts: list[Conflict]) -> set[tuple[str, str]]:
    pairs: set[tuple[str, str]] = set()
    for conflict in conflicts:
        ids = list(conflict.proposal_ids)
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                pairs.add(_pair_key(ids[i], ids[j]))
    return pairs


def _pair_key(left: str, right: str) -> tuple[str, str]:
    return tuple(sorted((left, right)))  # type: ignore[return-value]


def _sum_cost(proposals: list[Proposal]) -> dict[str, int]:
    total = {"minerals": 0, "vespene": 0}
    for proposal in proposals:
        total["minerals"] += int(proposal.resource_cost.get("minerals", 0))
        total["vespene"] += int(proposal.resource_cost.get("vespene", 0))
    return total
