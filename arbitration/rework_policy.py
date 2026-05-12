from __future__ import annotations

from dataclasses import dataclass, field

from state.task_board import Proposal


@dataclass(frozen=True)
class ReworkPlan:
    rework_targets: tuple[str, ...]
    frozen_proposals: tuple[str, ...]
    new_constraints: dict[str, dict] = field(default_factory=dict)


class ReworkPolicy:
    """Build targeted rework plan without forcing full recalculation."""

    def build_plan(
        self,
        approved: tuple[Proposal, ...],
        rejected: tuple[Proposal, ...],
        constraints_by_task: dict[str, dict],
    ) -> ReworkPlan:
        frozen = tuple(item.proposal_id for item in sorted(approved, key=lambda value: value.proposal_id))
        targets = tuple(
            sorted(
                {item.task_id for item in rejected},
            )
        )
        return ReworkPlan(
            rework_targets=targets,
            frozen_proposals=frozen,
            new_constraints=constraints_by_task,
        )
