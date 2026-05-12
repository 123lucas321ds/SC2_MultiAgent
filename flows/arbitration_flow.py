from __future__ import annotations

from dataclasses import dataclass, field

from arbitration.conflict_detector import Conflict, ConflictDetector, ConflictType
from arbitration.feasibility_solver import FeasibilitySolver
from arbitration.rework_policy import ReworkPlan, ReworkPolicy
from state.reservation_store import Reservation, ReservationStore
from state.task_board import Proposal


@dataclass(frozen=True)
class ArbitrationDecision:
    approved: bool
    conflicts: tuple[Conflict, ...]
    final_plan: tuple[str, ...]
    approved_proposal_ids: tuple[str, ...]
    rejected_proposal_ids: tuple[str, ...]
    rework_targets: tuple[str, ...]
    frozen_proposals: tuple[str, ...]
    new_constraints: dict[str, dict] = field(default_factory=dict)
    reservation_errors: dict[str, str] = field(default_factory=dict)


class ArbitrationFlow:
    def __init__(
        self,
        conflict_detector: ConflictDetector | None = None,
        feasibility_solver: FeasibilitySolver | None = None,
        rework_policy: ReworkPolicy | None = None,
    ) -> None:
        self._conflict_detector = conflict_detector or ConflictDetector()
        self._feasibility_solver = feasibility_solver or FeasibilitySolver()
        self._rework_policy = rework_policy or ReworkPolicy()

    def run(
        self,
        proposals: list[Proposal],
        resource_budget: dict[str, int] | None = None,
        reservation_store: ReservationStore | None = None,
        current_cycle: int = 0,
        reservation_ttl: int = 2,
    ) -> ArbitrationDecision:
        conflicts = self._conflict_detector.detect(proposals, resource_budget=resource_budget)
        solve_result = self._feasibility_solver.solve(
            proposals=proposals,
            conflicts=conflicts,
            resource_budget=resource_budget,
        )

        approved = list(solve_result.approved)
        rejected = list(solve_result.rejected)
        reservation_errors: dict[str, str] = {}
        mutable_conflicts = list(conflicts)
        constraints = dict(solve_result.constraints_by_task)

        if reservation_store is not None:
            still_approved: list[Proposal] = []
            for proposal in approved:
                reservation = _proposal_to_reservation(proposal, current_cycle, reservation_ttl)
                ok, reason = reservation_store.try_reserve(reservation, current_cycle=current_cycle)
                if ok:
                    still_approved.append(proposal)
                    continue
                rejected.append(proposal)
                if reason:
                    reservation_errors[proposal.proposal_id] = reason
                    mutable_conflicts.append(
                        Conflict(
                            conflict_type=ConflictType.RESERVATION,
                            proposal_ids=(proposal.proposal_id,),
                            task_ids=(proposal.task_id,),
                            message=f"reservation rejected: {reason}",
                            details={"reservation_id": reservation.reservation_id},
                        )
                    )
                    constraints.setdefault(proposal.task_id, {})
                    constraints[proposal.task_id]["reservation_error"] = reason
            approved = still_approved

        rework_plan: ReworkPlan = self._rework_policy.build_plan(
            approved=tuple(approved),
            rejected=tuple(rejected),
            constraints_by_task=constraints,
        )
        final_plan = tuple(item.proposal_id for item in approved)
        return ArbitrationDecision(
            approved=len(rework_plan.rework_targets) == 0,
            conflicts=tuple(mutable_conflicts),
            final_plan=final_plan,
            approved_proposal_ids=tuple(item.proposal_id for item in approved),
            rejected_proposal_ids=tuple(item.proposal_id for item in rejected),
            rework_targets=rework_plan.rework_targets,
            frozen_proposals=rework_plan.frozen_proposals,
            new_constraints=rework_plan.new_constraints,
            reservation_errors=reservation_errors,
        )


def _proposal_to_reservation(proposal: Proposal, current_cycle: int, reservation_ttl: int) -> Reservation:
    return Reservation(
        reservation_id=f"reservation::{proposal.proposal_id}",
        instance_id=proposal.instance_id,
        task_id=proposal.task_id,
        resource_budget=proposal.resource_cost,
        unit_leases=tuple(sorted(proposal.unit_locks)),
        slot_locks=tuple(sorted(proposal.slot_locks)),
        position_locks=tuple(sorted(proposal.position_locks)),
        ttl_cycles=reservation_ttl,
        created_cycle=current_cycle,
    )
