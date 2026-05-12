from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Any, Callable, Mapping

from flows.arbitration_flow import ArbitrationDecision, ArbitrationFlow
from flows.proposal_flow import ProposalFlow
from state.reservation_store import ReservationStore
from state.task_board import Proposal, Task, TaskBoard, TaskStatus

from .message_schema import SubAgentTaskRequest, SubAgentTaskResult
from .subagent_runtime import SubAgentRuntime


@dataclass(frozen=True)
class Phase3CycleResult:
    proposal_results: tuple[SubAgentTaskResult, ...]
    proposals: tuple[Proposal, ...]
    arbitration_decision: ArbitrationDecision
    approved_task_ids: tuple[str, ...] = field(default_factory=tuple)
    rework_task_ids: tuple[str, ...] = field(default_factory=tuple)


class MainAgent:
    """Phase 3 orchestrator for proposal -> arbitration -> rework workflow."""

    def __init__(
        self,
        instance_id: str,
        subagent_runtime: SubAgentRuntime,
        task_board: TaskBoard,
        proposal_flow: ProposalFlow,
        arbitration_flow: ArbitrationFlow,
        reservation_store: ReservationStore,
        proposal_parallelism: int = 4,
        runtime_context_provider: Callable[[], Mapping[str, Any]] | None = None,
    ) -> None:
        self.instance_id = instance_id
        self._subagent_runtime = subagent_runtime
        self._task_board = task_board
        self._proposal_flow = proposal_flow
        self._arbitration_flow = arbitration_flow
        self._reservation_store = reservation_store
        self._proposal_parallelism = proposal_parallelism
        self._runtime_context_provider = runtime_context_provider

    def register_tasks(self, tasks: list[Task]) -> None:
        for task in tasks:
            if task.instance_id != self.instance_id:
                raise ValueError(
                    f"task instance mismatch: expected={self.instance_id}, got={task.instance_id}"
                )
            self._task_board.add_task(task)

    async def run_phase3_cycle_async(
        self,
        resource_budget: dict[str, int],
        current_cycle: int,
    ) -> Phase3CycleResult:
        proposal_results, proposals = await self._proposal_stage_async()
        decision = self._arbitration_stage(proposals, resource_budget, current_cycle=current_cycle)
        approved_tasks = [
            proposal.task_id for proposal in proposals if proposal.proposal_id in set(decision.approved_proposal_ids)
        ]
        self._task_board.mark_approved(approved_tasks)
        self._task_board.mark_rework_required(list(decision.rework_targets))
        return Phase3CycleResult(
            proposal_results=tuple(proposal_results),
            proposals=tuple(proposals),
            arbitration_decision=decision,
            approved_task_ids=tuple(sorted(set(approved_tasks))),
            rework_task_ids=decision.rework_targets,
        )

    def run_phase3_cycle(self, resource_budget: dict[str, int], current_cycle: int) -> Phase3CycleResult:
        return _run_sync(
            self.run_phase3_cycle_async(resource_budget=resource_budget, current_cycle=current_cycle)
        )

    async def _proposal_stage_async(self) -> tuple[list[SubAgentTaskResult], list[Proposal]]:
        tasks = [
            item
            for item in self._task_board.list_tasks(self.instance_id)
            if item.status in (TaskStatus.PENDING, TaskStatus.REWORK_REQUIRED)
        ]
        if not tasks:
            return [], []

        results: list[SubAgentTaskResult] = []
        proposals: list[Proposal] = []
        semaphore = asyncio.Semaphore(max(1, int(self._proposal_parallelism)))

        async def _run_with_limit(task: Task) -> tuple[Task, SubAgentTaskResult]:
            async with semaphore:
                result = await self._run_single_task_async(task)
                return task, result

        pending = [asyncio.create_task(_run_with_limit(task)) for task in tasks]
        for done in asyncio.as_completed(pending):
            task, result = await done
            proposal = self._proposal_flow.build_proposal(task, result)
            self._task_board.add_proposal(proposal)
            results.append(result)
            proposals.append(proposal)
        proposals.sort(key=lambda item: (-item.priority, item.proposal_id))
        return results, proposals

    async def _run_single_task_async(self, task: Task) -> SubAgentTaskResult:
        constraints = dict(task.constraints)
        candidate_tools = tuple(_safe_list(constraints.get("candidate_tools")))
        context = self._build_request_context(constraints=constraints)
        request = SubAgentTaskRequest(
            task_id=task.task_id,
            task_type=task.task_type,
            goal=task.goal,
            skill_name=task.skill_name,
            instance_id=self.instance_id,
            context=context,
            constraints=constraints,
            candidate_tools=candidate_tools,
            max_reasoning_rounds=int(constraints.get("max_reasoning_rounds", 4)),
            max_tool_calls=int(constraints.get("max_tool_calls", 8)),
        )
        return await self._subagent_runtime.run_task_async(request)

    def _build_request_context(self, *, constraints: Mapping[str, Any]) -> Mapping[str, Any]:
        merged: dict[str, Any] = {}
        raw_context = constraints.get("context")
        if isinstance(raw_context, Mapping):
            merged.update(dict(raw_context))
        if self._runtime_context_provider is not None:
            try:
                runtime_ctx = dict(self._runtime_context_provider() or {})
            except Exception:
                runtime_ctx = {}
            if runtime_ctx:
                merged["runtime"] = runtime_ctx
        return merged

    def _arbitration_stage(
        self,
        proposals: list[Proposal],
        resource_budget: dict[str, int],
        current_cycle: int,
    ) -> ArbitrationDecision:
        return self._arbitration_flow.run(
            proposals=proposals,
            resource_budget=resource_budget,
            reservation_store=self._reservation_store,
            current_cycle=current_cycle,
            reservation_ttl=2,
        )


def _safe_list(value: object) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item) for item in value]


def _run_sync(awaitable):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "MainAgent sync API cannot run inside an active event loop; use run_phase3_cycle_async instead."
    )
