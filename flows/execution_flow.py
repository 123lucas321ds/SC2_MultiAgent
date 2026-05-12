from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Mapping

from state.task_board import Proposal, TaskBoard, TaskStatus
from tools.executor import ToolExecutionRequest, ToolExecutor


@dataclass(frozen=True)
class ExecutionFlowResult:
    accepted_commands: int
    rejected_commands: int
    runtime_errors: tuple[str, ...]
    executed_task_ids: tuple[str, ...]
    failed_task_ids: tuple[str, ...]
    command_receipts: tuple["CommandReceipt", ...]


@dataclass(frozen=True)
class CommandReceipt:
    proposal_id: str
    task_id: str
    action_id: str
    tool_name: str
    accepted: bool
    blocked_reason: str | None = None
    error: str | None = None


class ExecutionFlow:
    """
    Execute approved actions and produce structured execution report.

    Scope:
    - Consume approved proposals from arbitration output.
    - Call tool runtime for each action.
    - Update task execution status.
    """

    async def run_async(
        self,
        proposals: tuple[Proposal, ...],
        approved_proposal_ids: tuple[str, ...],
        tool_executor: ToolExecutor,
        task_board: TaskBoard,
        instance_id: str,
        current_cycle: int,
        allowed_tools: set[str] | None = None,
    ) -> ExecutionFlowResult:
        approved_set = set(approved_proposal_ids)
        approved_proposals = [item for item in proposals if item.proposal_id in approved_set]
        accepted = 0
        rejected = 0
        runtime_errors: list[str] = []
        receipts: list[CommandReceipt] = []
        executed_tasks: set[str] = set()
        failed_tasks: set[str] = set()

        for proposal in approved_proposals:
            if not proposal.actions:
                task_board.update_status(proposal.task_id, TaskStatus.REWORK_REQUIRED)
                failed_tasks.add(proposal.task_id)
                runtime_errors.append(f"{proposal.task_id}: proposal contains no actions")
                continue

            proposal_failed = False
            task_board.update_status(proposal.task_id, TaskStatus.EXECUTING)
            for action in proposal.actions:
                result = await tool_executor.execute_async(
                    ToolExecutionRequest(
                        tool_name=action.tool_name,
                        inputs=_build_action_inputs(action_id=action.action_id, cycle=current_cycle),
                        instance_id=instance_id,
                        task_id=proposal.task_id,
                        agent_id="execution_flow",
                    ),
                    allowed_tools=allowed_tools,
                )
                receipt = CommandReceipt(
                    proposal_id=proposal.proposal_id,
                    task_id=proposal.task_id,
                    action_id=action.action_id,
                    tool_name=action.tool_name,
                    accepted=result.success,
                    blocked_reason=result.blocked_reason,
                    error=result.error,
                )
                receipts.append(receipt)

                if result.success:
                    accepted += 1
                    continue

                rejected += 1
                proposal_failed = True
                failed_tasks.add(proposal.task_id)
                if result.error:
                    runtime_errors.append(f"{proposal.task_id}/{action.tool_name}: {result.error}")
                if result.blocked_reason:
                    runtime_errors.append(f"{proposal.task_id}/{action.tool_name}: {result.blocked_reason}")

            if proposal_failed:
                task_board.update_status(proposal.task_id, TaskStatus.REWORK_REQUIRED)
            else:
                executed_tasks.add(proposal.task_id)

        return ExecutionFlowResult(
            accepted_commands=accepted,
            rejected_commands=rejected,
            runtime_errors=tuple(runtime_errors),
            executed_task_ids=tuple(sorted(executed_tasks)),
            failed_task_ids=tuple(sorted(failed_tasks)),
            command_receipts=tuple(receipts),
        )

    def run(
        self,
        proposals: tuple[Proposal, ...],
        approved_proposal_ids: tuple[str, ...],
        tool_executor: ToolExecutor,
        task_board: TaskBoard,
        instance_id: str,
        current_cycle: int,
        allowed_tools: set[str] | None = None,
    ) -> ExecutionFlowResult:
        return _run_sync(
            self.run_async(
                proposals=proposals,
                approved_proposal_ids=approved_proposal_ids,
                tool_executor=tool_executor,
                task_board=task_board,
                instance_id=instance_id,
                current_cycle=current_cycle,
                allowed_tools=allowed_tools,
            )
        )


def _build_action_inputs(action_id: str, cycle: int) -> Mapping[str, object]:
    return {
        "execution_action_id": action_id,
        "execution_cycle": cycle,
    }


def _run_sync(awaitable):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "ExecutionFlow sync API cannot run inside an active event loop; use run_async instead."
    )
