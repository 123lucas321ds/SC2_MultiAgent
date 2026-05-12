from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class SubAgentTaskRequest:
    task_id: str
    task_type: str
    goal: str
    skill_name: str | None = None
    instance_id: str | None = None
    context: Mapping[str, Any] = field(default_factory=dict)
    constraints: Mapping[str, Any] = field(default_factory=dict)
    candidate_tools: tuple[str, ...] = field(default_factory=tuple)
    validation_flags: Mapping[str, bool] = field(default_factory=dict)
    max_reasoning_rounds: int = 4
    max_tool_calls: int = 8
    max_parallel_tool_calls: int = 1


@dataclass(frozen=True)
class ReActRoundTrace:
    round_index: int
    step_hint: str
    tool_name: str
    reason: str
    success: bool
    batch_id: str | None = None
    batch_group: str | None = None
    depends_on_batches: tuple[str, ...] = field(default_factory=tuple)
    blocked_reason: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ValidationResult:
    rule: str
    passed: bool
    detail: str


@dataclass(frozen=True)
class ToolFailureReceipt:
    batch_id: str
    round_index: int
    tool_name: str
    batch_group: str
    retryable: bool
    blocked_reason: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class ReActBatchTrace:
    batch_id: str
    round_index: int
    step_hint: str
    batch_group: str
    depends_on_batches: tuple[str, ...] = field(default_factory=tuple)
    planned_tools: tuple[str, ...] = field(default_factory=tuple)
    executed_tools: tuple[str, ...] = field(default_factory=tuple)
    success_count: int = 0
    failure_count: int = 0
    status: str = "unknown"


@dataclass(frozen=True)
class SubAgentTaskResult:
    task_id: str
    task_type: str
    skill_name: str
    final_status: str
    summary: str
    termination_reason: str
    rounds_used: int
    tool_calls_used: int
    observations_used: tuple[str, ...]
    actions_taken: tuple[str, ...]
    validation_results: tuple[ValidationResult, ...]
    react_trace: tuple[ReActRoundTrace, ...]
    batch_trace: tuple[ReActBatchTrace, ...] = field(default_factory=tuple)
    failure_receipts: tuple[ToolFailureReceipt, ...] = field(default_factory=tuple)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
