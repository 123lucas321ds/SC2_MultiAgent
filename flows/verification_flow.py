from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
from typing import TYPE_CHECKING

from state.task_board import TaskBoard, TaskStatus

if TYPE_CHECKING:
    from agents.main_agent import Phase3CycleResult

    from .execution_flow import ExecutionFlowResult


class VerificationStatus(str, Enum):
    ACCEPTED_BY_GAME = "accepted_by_game"
    IN_PROGRESS = "in_progress"
    FAILED = "failed"
    INSUFFICIENT_EVIDENCE = "insufficient_evidence"


@dataclass(frozen=True)
class VerificationFlowResult:
    status: str
    status_matrix: dict[str, str]
    root_causes: tuple[str, ...]
    recommendation: str
    accepted_by_game: tuple[str, ...]
    in_progress: tuple[str, ...]
    failed: tuple[str, ...]
    insufficient_evidence: tuple[str, ...]


class VerificationFlow:
    """
    Verify execution outcome and emit structured summary.

    Output classes follow the plan document:
    - accepted_by_game / in_progress / failed / insufficient_evidence
    - root_causes / recommendation
    """

    def run(
        self,
        execution_result: "ExecutionFlowResult",
        phase3_result: "Phase3CycleResult",
        task_board: TaskBoard,
    ) -> VerificationFlowResult:
        approved_tasks = list(phase3_result.approved_task_ids)
        grouped: dict[str, list] = {}
        for receipt in execution_result.command_receipts:
            grouped.setdefault(receipt.task_id, []).append(receipt)

        status_matrix: dict[str, str] = {}
        root_causes = list(execution_result.runtime_errors)
        accepted_ids: list[str] = []
        in_progress_ids: list[str] = []
        failed_ids: list[str] = []
        insufficient_ids: list[str] = []

        for task_id in approved_tasks:
            receipts = grouped.get(task_id, [])
            accepted_count = sum(1 for item in receipts if item.accepted)
            rejected_count = sum(1 for item in receipts if not item.accepted)

            if accepted_count > 0 and rejected_count == 0:
                status = VerificationStatus.ACCEPTED_BY_GAME
                accepted_ids.append(task_id)
                task_board.update_status(task_id, TaskStatus.DONE)
            elif accepted_count > 0 and rejected_count > 0:
                status = VerificationStatus.IN_PROGRESS
                in_progress_ids.append(task_id)
                task_board.update_status(task_id, TaskStatus.EXECUTING)
            elif accepted_count == 0 and rejected_count > 0:
                status = VerificationStatus.FAILED
                failed_ids.append(task_id)
                task_board.update_status(task_id, TaskStatus.REWORK_REQUIRED)
            else:
                status = VerificationStatus.INSUFFICIENT_EVIDENCE
                insufficient_ids.append(task_id)
                task_board.update_status(task_id, TaskStatus.REWORK_REQUIRED)
                root_causes.append(f"{task_id}: no execution receipt")

            status_matrix[task_id] = status.value

        overall_status = _resolve_overall_status(
            failed=failed_ids,
            insufficient=insufficient_ids,
            in_progress=in_progress_ids,
            accepted=accepted_ids,
        )
        recommendation = _build_recommendation(overall_status)
        return VerificationFlowResult(
            status=overall_status.value,
            status_matrix=status_matrix,
            root_causes=tuple(sorted(set(root_causes))),
            recommendation=recommendation,
            accepted_by_game=tuple(sorted(accepted_ids)),
            in_progress=tuple(sorted(in_progress_ids)),
            failed=tuple(sorted(failed_ids)),
            insufficient_evidence=tuple(sorted(insufficient_ids)),
        )


def _resolve_overall_status(
    failed: list[str],
    insufficient: list[str],
    in_progress: list[str],
    accepted: list[str],
) -> VerificationStatus:
    if failed:
        return VerificationStatus.FAILED
    if insufficient:
        return VerificationStatus.INSUFFICIENT_EVIDENCE
    if in_progress:
        return VerificationStatus.IN_PROGRESS
    if accepted:
        return VerificationStatus.ACCEPTED_BY_GAME
    return VerificationStatus.INSUFFICIENT_EVIDENCE


def _build_recommendation(status: VerificationStatus) -> str:
    if status == VerificationStatus.FAILED:
        return "run_local_retry_or_replan"
    if status == VerificationStatus.INSUFFICIENT_EVIDENCE:
        return "collect_more_observation_and_retry"
    if status == VerificationStatus.IN_PROGRESS:
        return "monitor_progress_and_verify_again"
    return "continue_and_schedule_next_wakeup"
