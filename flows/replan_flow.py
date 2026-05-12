from __future__ import annotations

from dataclasses import dataclass

from .verification_flow import VerificationFlowResult, VerificationStatus


@dataclass(frozen=True)
class ReplanFlowResult:
    should_replan: bool
    reason: str
    constraints_patch: dict[str, dict]
    target_task_ids: tuple[str, ...]


class ReplanFlow:
    """Decide whether to trigger local replan based on verification output."""

    def run(self, verification_result: VerificationFlowResult) -> ReplanFlowResult:
        status = VerificationStatus(verification_result.status)
        if status == VerificationStatus.FAILED:
            if not verification_result.failed:
                return ReplanFlowResult(
                    should_replan=False,
                    reason="no_replan_needed",
                    constraints_patch={},
                    target_task_ids=tuple(),
                )
            patch = {
                task_id: {
                    "replan_required": True,
                    "failure_reason": "execution_failed",
                }
                for task_id in verification_result.failed
            }
            return ReplanFlowResult(
                should_replan=True,
                reason="verification_failed",
                constraints_patch=patch,
                target_task_ids=tuple(sorted(patch.keys())),
            )
        if status == VerificationStatus.INSUFFICIENT_EVIDENCE:
            if not verification_result.insufficient_evidence:
                return ReplanFlowResult(
                    should_replan=False,
                    reason="no_replan_needed",
                    constraints_patch={},
                    target_task_ids=tuple(),
                )
            patch = {
                task_id: {
                    "replan_required": True,
                    "failure_reason": "insufficient_evidence",
                }
                for task_id in verification_result.insufficient_evidence
            }
            return ReplanFlowResult(
                should_replan=True,
                reason="insufficient_evidence",
                constraints_patch=patch,
                target_task_ids=tuple(sorted(patch.keys())),
            )
        return ReplanFlowResult(
            should_replan=False,
            reason="no_replan_needed",
            constraints_patch={},
            target_task_ids=tuple(),
        )
