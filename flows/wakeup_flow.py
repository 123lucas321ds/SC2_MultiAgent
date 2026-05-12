from __future__ import annotations

from dataclasses import dataclass

from .verification_flow import VerificationFlowResult, VerificationStatus


@dataclass(frozen=True)
class WakeupFlowResult:
    suggested_wakeup_cycle: int
    watch_targets: tuple[str, ...]
    risk_hints: tuple[str, ...]
    preemptive_wakeup_conditions: tuple[str, ...]


class WakeupFlow:
    """Generate wakeup suggestion from verification summary."""

    def run(
        self,
        verification_result: VerificationFlowResult,
        current_cycle: int,
        default_window_cycles: int = 5,
    ) -> WakeupFlowResult:
        status = VerificationStatus(verification_result.status)
        if status == VerificationStatus.FAILED:
            offset = 1
            risk_hints = verification_result.root_causes or ("execution_failed",)
            preemptive = ("retry_budget_available", "critical_task_blocked")
            watch_targets = verification_result.failed
        elif status == VerificationStatus.INSUFFICIENT_EVIDENCE:
            offset = 1
            risk_hints = verification_result.root_causes or ("verification_evidence_missing",)
            preemptive = ("new_observation_arrived",)
            watch_targets = verification_result.insufficient_evidence
        elif status == VerificationStatus.IN_PROGRESS:
            offset = max(1, default_window_cycles // 2)
            risk_hints = ("action_partially_applied",)
            preemptive = ("task_state_regressed",)
            watch_targets = verification_result.in_progress
        else:
            offset = max(1, default_window_cycles)
            risk_hints = tuple()
            preemptive = ("high_priority_interrupt",)
            watch_targets = verification_result.accepted_by_game

        return WakeupFlowResult(
            suggested_wakeup_cycle=current_cycle + offset,
            watch_targets=tuple(sorted(set(watch_targets))),
            risk_hints=tuple(sorted(set(risk_hints))),
            preemptive_wakeup_conditions=tuple(sorted(set(preemptive))),
        )
