from __future__ import annotations

from typing import TYPE_CHECKING

from state.task_board import Proposal, ProposalAction, Task

if TYPE_CHECKING:
    from agents.message_schema import SubAgentTaskResult


class ProposalFlow:
    """Convert sub-agent task result into structured proposal."""

    def __init__(self) -> None:
        self._sequence = 0

    def build_proposal(self, task: Task, result: "SubAgentTaskResult") -> Proposal:
        self._sequence += 1
        proposal_id = f"proposal::{task.task_id}::{self._sequence:04d}"

        action_tools = list(result.actions_taken)
        if not action_tools:
            fallback = task.constraints.get("fallback_tool_name")
            if isinstance(fallback, str) and fallback:
                action_tools = [fallback]
            else:
                action_tools = ["noop_observation"]

        actions: list[ProposalAction] = []
        for idx, tool_name in enumerate(action_tools):
            actions.append(
                ProposalAction(
                    action_id=f"{proposal_id}::action::{idx + 1}",
                    tool_name=tool_name,
                    eta_start=int(task.constraints.get("eta_start", 0)),
                    eta_end=int(task.constraints.get("eta_end", 1)),
                    resource_cost=_parse_cost(task.constraints.get("resource_cost")),
                    slot_locks=tuple(_to_list(task.constraints.get("slot_locks"))),
                    unit_locks=tuple(_to_list(task.constraints.get("unit_locks"))),
                    position_locks=tuple(_to_list(task.constraints.get("position_locks"))),
                    must_do=bool(task.constraints.get("must_do", True)),
                )
            )

        return Proposal(
            proposal_id=proposal_id,
            task_id=task.task_id,
            instance_id=task.instance_id,
            priority=task.priority,
            actions=tuple(actions),
            expected_value=float(task.constraints.get("expected_value", task.priority)),
            notes=result.summary,
        )


def _parse_cost(raw: object) -> dict[str, int]:
    if not isinstance(raw, dict):
        return {}
    return {
        "minerals": int(raw.get("minerals", 0)),
        "vespene": int(raw.get("vespene", 0)),
    }


def _to_list(raw: object) -> list[str]:
    if not isinstance(raw, list):
        return []
    return [str(item) for item in raw]
