from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class TaskStatus(str, Enum):
    PENDING = "pending"
    PROPOSED = "proposed"
    APPROVED = "approved"
    REWORK_REQUIRED = "rework_required"
    EXECUTING = "executing"
    DONE = "done"
    FAILED = "failed"


@dataclass(frozen=True)
class Task:
    task_id: str
    instance_id: str
    goal: str
    task_type: str
    priority: int = 50
    constraints: Mapping[str, Any] = field(default_factory=dict)
    deadline: int | None = None
    status: TaskStatus = TaskStatus.PENDING
    skill_name: str | None = None

    def with_status(self, status: TaskStatus) -> "Task":
        return Task(
            task_id=self.task_id,
            instance_id=self.instance_id,
            goal=self.goal,
            task_type=self.task_type,
            priority=self.priority,
            constraints=dict(self.constraints),
            deadline=self.deadline,
            status=status,
            skill_name=self.skill_name,
        )


@dataclass(frozen=True)
class ProposalAction:
    action_id: str
    tool_name: str
    eta_start: int = 0
    eta_end: int = 1
    resource_cost: Mapping[str, int] = field(default_factory=dict)
    slot_locks: tuple[str, ...] = field(default_factory=tuple)
    unit_locks: tuple[str, ...] = field(default_factory=tuple)
    position_locks: tuple[str, ...] = field(default_factory=tuple)
    must_do: bool = True


@dataclass(frozen=True)
class Proposal:
    proposal_id: str
    task_id: str
    instance_id: str
    priority: int
    actions: tuple[ProposalAction, ...]
    expected_value: float = 0.0
    notes: str | None = None

    @property
    def resource_cost(self) -> dict[str, int]:
        total = {"minerals": 0, "vespene": 0}
        for action in self.actions:
            total["minerals"] += int(action.resource_cost.get("minerals", 0))
            total["vespene"] += int(action.resource_cost.get("vespene", 0))
        return total

    @property
    def slot_locks(self) -> set[str]:
        merged: set[str] = set()
        for action in self.actions:
            merged.update(action.slot_locks)
        return merged

    @property
    def unit_locks(self) -> set[str]:
        merged: set[str] = set()
        for action in self.actions:
            merged.update(action.unit_locks)
        return merged

    @property
    def position_locks(self) -> set[str]:
        merged: set[str] = set()
        for action in self.actions:
            merged.update(action.position_locks)
        return merged


class TaskBoard:
    """Instance-scoped task/proposal board used in Phase 3."""

    def __init__(self) -> None:
        self._tasks: dict[str, Task] = {}
        self._proposals: dict[str, list[Proposal]] = {}

    def add_task(self, task: Task) -> None:
        if task.task_id in self._tasks:
            raise ValueError(f"task already exists: {task.task_id}")
        self._tasks[task.task_id] = task
        self._proposals.setdefault(task.task_id, [])

    def get_task(self, task_id: str) -> Task:
        task = self._tasks.get(task_id)
        if task is None:
            raise KeyError(f"task not found: {task_id}")
        return task

    def list_tasks(self, instance_id: str, status: TaskStatus | None = None) -> list[Task]:
        values = [task for task in self._tasks.values() if task.instance_id == instance_id]
        if status is not None:
            values = [task for task in values if task.status == status]
        return sorted(values, key=lambda item: (-item.priority, item.task_id))

    def update_status(self, task_id: str, status: TaskStatus) -> Task:
        task = self.get_task(task_id)
        updated = task.with_status(status)
        self._tasks[task_id] = updated
        return updated

    def add_proposal(self, proposal: Proposal) -> None:
        task = self.get_task(proposal.task_id)
        if proposal.instance_id != task.instance_id:
            raise ValueError(
                f"proposal instance mismatch: task_instance={task.instance_id}, proposal_instance={proposal.instance_id}"
            )
        self._proposals.setdefault(proposal.task_id, []).append(proposal)
        self._tasks[proposal.task_id] = task.with_status(TaskStatus.PROPOSED)

    def list_proposals(self, instance_id: str) -> list[Proposal]:
        result: list[Proposal] = []
        for task_id, proposals in self._proposals.items():
            task = self._tasks.get(task_id)
            if task is None or task.instance_id != instance_id:
                continue
            result.extend(proposals)
        return sorted(result, key=lambda item: (-item.priority, item.proposal_id))

    def latest_proposal_by_task(self, instance_id: str) -> list[Proposal]:
        result: list[Proposal] = []
        for task in self.list_tasks(instance_id):
            candidates = self._proposals.get(task.task_id, [])
            if candidates:
                result.append(candidates[-1])
        return sorted(result, key=lambda item: (-item.priority, item.proposal_id))

    def mark_rework_required(self, task_ids: list[str]) -> None:
        for task_id in task_ids:
            if task_id not in self._tasks:
                continue
            self.update_status(task_id, TaskStatus.REWORK_REQUIRED)

    def mark_approved(self, task_ids: list[str]) -> None:
        for task_id in task_ids:
            if task_id not in self._tasks:
                continue
            self.update_status(task_id, TaskStatus.APPROVED)

    def clear_proposals(self, task_id: str) -> None:
        self._proposals[task_id] = []
