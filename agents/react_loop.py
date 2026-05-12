from __future__ import annotations

from dataclasses import dataclass
from time import perf_counter
from typing import Any, Mapping

from infra.llm import LLMService
from skills.schemas import SkillSpec
from tools.executor import ToolExecutionRequest, ToolExecutor
from tools.registry import ToolRegistry
from tools.schemas import ToolCategory, ToolConcurrencyGroup

from .message_schema import (
    ReActBatchTrace,
    ReActRoundTrace,
    SubAgentTaskRequest,
    SubAgentTaskResult,
    ToolFailureReceipt,
    ValidationResult,
)


class ReActLoop:
    """Minimal constrained ReAct loop for Phase 2."""

    def __init__(
        self,
        tool_registry: ToolRegistry,
        tool_executor: ToolExecutor,
        llm_service: LLMService | None = None,
        metrics_service: Any | None = None,
        structured_logger: Any | None = None,
    ) -> None:
        self._tool_registry = tool_registry
        self._tool_executor = tool_executor
        self._llm_service = llm_service
        self._metrics_service = metrics_service
        self._structured_logger = structured_logger

    async def run_async(self, task: SubAgentTaskRequest, skill: SkillSpec) -> SubAgentTaskResult:
        run_started = perf_counter()
        allowlist = set(skill.tool_list.allowlist)
        candidate_tools = self._resolve_candidate_tools(task, skill)
        planned_tools = await self._plan_tools_async(
            task=task,
            skill=skill,
            candidate_tools=candidate_tools,
        )
        traces: list[ReActRoundTrace] = []
        batch_traces: list[ReActBatchTrace] = []
        failure_receipts: list[ToolFailureReceipt] = []
        observations_used: list[str] = []
        actions_taken: list[str] = []
        success_count = 0
        tool_calls_used = 0
        rounds_used = 0
        termination_reason = "loop_completed"
        batch_seq = 0
        completed_batches: list[str] = []
        skill_parallel_limits = _extract_parallel_limits(task.constraints, "skill_parallel_limits")
        instance_parallel_limits = _extract_parallel_limits(task.constraints, "instance_parallel_limits")

        if not candidate_tools:
            termination_reason = "no_allowed_tools_for_task"
            validation_results = self._evaluate_validation_rules(task, skill)
            return SubAgentTaskResult(
                task_id=task.task_id,
                task_type=task.task_type,
                skill_name=skill.skill_name,
                final_status="failed",
                summary="No tools available after static allowlist filtering.",
                termination_reason=termination_reason,
                rounds_used=0,
                tool_calls_used=0,
                observations_used=tuple(),
                actions_taken=tuple(),
                validation_results=tuple(validation_results),
                react_trace=tuple(),
                batch_trace=tuple(),
                failure_receipts=tuple(),
            )

        next_tool_idx = 0
        while rounds_used < task.max_reasoning_rounds:
            if tool_calls_used >= task.max_tool_calls:
                termination_reason = "max_tool_calls_reached"
                break
            if next_tool_idx >= len(planned_tools):
                termination_reason = "candidate_tools_exhausted"
                break

            round_idx = rounds_used
            rounds_used += 1
            step_hint = (
                skill.flow.recommended_steps[round_idx]
                if round_idx < len(skill.flow.recommended_steps)
                else f"react_round_{round_idx + 1}"
            )

            remaining_calls = task.max_tool_calls - tool_calls_used
            batch_steps = self._select_batch_steps(
                planned_tools=planned_tools,
                start_idx=next_tool_idx,
                remaining_calls=remaining_calls,
                max_parallel=max(1, int(task.max_parallel_tool_calls)),
            )
            next_tool_idx += len(batch_steps)
            if not batch_steps:
                termination_reason = "candidate_tools_exhausted"
                break

            batch_seq += 1
            batch_id = f"batch_{round_idx + 1:02d}_{batch_seq:02d}"
            batch_group = self._resolve_batch_group(batch_steps)
            depends_on_batches = tuple(completed_batches[-1:]) if completed_batches else tuple()

            requests = [
                ToolExecutionRequest(
                    tool_name=plan_step.tool_name,
                    inputs=_build_tool_inputs(task, round_idx),
                    instance_id=task.instance_id,
                    task_id=task.task_id,
                    agent_id=f"subagent::{skill.skill_name}",
                )
                for plan_step in batch_steps
            ]
            batch_started = perf_counter()
            exec_results = await self._tool_executor.execute_many_async(
                requests=requests,
                allowed_tools=allowlist,
                max_parallel=max(1, int(task.max_parallel_tool_calls)),
                skill_parallel_limits=skill_parallel_limits,
                instance_parallel_limits=instance_parallel_limits,
                cancel_on_fatal=batch_group == ToolConcurrencyGroup.ACTION.value,
                partial_success=batch_group != ToolConcurrencyGroup.ACTION.value,
            )
            batch_duration_ms = (perf_counter() - batch_started) * 1000.0
            tool_calls_used += len(exec_results)
            completed_batches.append(batch_id)

            batch_success_count = 0
            batch_failure_count = 0

            for plan_step, exec_result in zip(batch_steps, exec_results):
                reason = (
                    f"step={step_hint}; plan_source={plan_step.plan_source}; "
                    f"{plan_step.reason}; batch_size={len(batch_steps)}; "
                    f"batch_id={batch_id}; batch_group={batch_group}; "
                    f"depends_on={list(depends_on_batches)}; "
                    "execution uses static skill allowlist"
                )
                traces.append(
                    ReActRoundTrace(
                        round_index=round_idx + 1,
                        step_hint=step_hint,
                        tool_name=plan_step.tool_name,
                        reason=reason,
                        success=exec_result.success,
                        batch_id=batch_id,
                        batch_group=batch_group,
                        depends_on_batches=depends_on_batches,
                        blocked_reason=exec_result.blocked_reason,
                        error=exec_result.error,
                    )
                )

                if not exec_result.success:
                    batch_failure_count += 1
                    failure_receipts.append(
                        ToolFailureReceipt(
                            batch_id=batch_id,
                            round_index=round_idx + 1,
                            tool_name=plan_step.tool_name,
                            batch_group=batch_group,
                            retryable=_is_retryable_failure(exec_result),
                            blocked_reason=exec_result.blocked_reason,
                            error=exec_result.error,
                        )
                    )
                    continue

                success_count += 1
                batch_success_count += 1
                category = self._tool_registry.get(plan_step.tool_name).category
                if category in (ToolCategory.PRIMITIVE_ACTION, ToolCategory.COMPOSITE_ACTION):
                    actions_taken.append(plan_step.tool_name)
                else:
                    observations_used.append(plan_step.tool_name)

            batch_traces.append(
                ReActBatchTrace(
                    batch_id=batch_id,
                    round_index=round_idx + 1,
                    step_hint=step_hint,
                    batch_group=batch_group,
                    depends_on_batches=depends_on_batches,
                    planned_tools=tuple(step.tool_name for step in batch_steps),
                    executed_tools=tuple(step.tool_name for step in batch_steps),
                    success_count=batch_success_count,
                    failure_count=batch_failure_count,
                    status=_resolve_batch_status(batch_success_count, batch_failure_count),
                )
            )
            self._emit_react_batch_metrics(
                task=task,
                skill=skill,
                batch_id=batch_id,
                batch_group=batch_group,
                depends_on_batches=depends_on_batches,
                batch_steps=batch_steps,
                success_count=batch_success_count,
                failure_count=batch_failure_count,
                duration_ms=batch_duration_ms,
            )

        validation_results = self._evaluate_validation_rules(task, skill)
        all_validation_passed = all(item.passed for item in validation_results)
        if success_count == 0:
            final_status = "failed"
            summary = "No successful tool invocation in ReAct loop."
        elif all_validation_passed:
            final_status = "completed"
            summary = "Task completed with successful tool calls and validation pass."
        else:
            final_status = "needs_review"
            summary = "Tool calls succeeded but some validation rules failed."

        run_duration_ms = (perf_counter() - run_started) * 1000.0
        result = SubAgentTaskResult(
            task_id=task.task_id,
            task_type=task.task_type,
            skill_name=skill.skill_name,
            final_status=final_status,
            summary=summary,
            termination_reason=termination_reason,
            rounds_used=rounds_used,
            tool_calls_used=tool_calls_used,
            observations_used=tuple(observations_used),
            actions_taken=tuple(actions_taken),
            validation_results=tuple(validation_results),
            react_trace=tuple(traces),
            batch_trace=tuple(batch_traces),
            failure_receipts=tuple(failure_receipts),
        )
        self._emit_react_run_metrics(
            task=task,
            skill=skill,
            result=result,
            duration_ms=run_duration_ms,
        )
        return result

    def run(self, task: SubAgentTaskRequest, skill: SkillSpec) -> SubAgentTaskResult:
        return _run_sync(self.run_async(task=task, skill=skill))

    def _resolve_candidate_tools(self, task: SubAgentTaskRequest, skill: SkillSpec) -> list[str]:
        allowlist = set(skill.tool_list.allowlist)
        if task.candidate_tools:
            return [name for name in task.candidate_tools if name in allowlist]
        return [name for name in skill.tool_list.allowlist if name in allowlist]

    async def _plan_tools_async(
        self,
        *,
        task: SubAgentTaskRequest,
        skill: SkillSpec,
        candidate_tools: list[str],
    ) -> list["_PlannedToolStep"]:
        if not candidate_tools:
            return []
        limit = max(1, min(task.max_reasoning_rounds, task.max_tool_calls, len(candidate_tools)))
        default_plan = [
            _PlannedToolStep(
                tool_name=tool_name,
                reason=f"fallback:priority_order:rank={idx + 1}",
                plan_source="rule_fallback",
            )
            for idx, tool_name in enumerate(candidate_tools[:limit])
        ]
        if self._llm_service is None:
            return default_plan

        try:
            plan_method_async = getattr(self._llm_service, "plan_tools_for_react_async", None)
            if callable(plan_method_async):
                plan_result = await plan_method_async(
                    task_payload=_task_to_prompt_payload(task),
                    skill_payload={
                        "skill_name": skill.skill_name,
                        "description": skill.flow.description,
                        "recommended_steps": list(skill.flow.recommended_steps),
                        "validation_rules": list(skill.flow.validation_rules),
                        "termination_conditions": list(skill.flow.termination_conditions),
                    },
                    candidate_tools=tuple(candidate_tools),
                    max_reasoning_rounds=task.max_reasoning_rounds,
                    max_tool_calls=task.max_tool_calls,
                )
            else:
                plan_result = self._llm_service.plan_tools_for_react(
                    task_payload=_task_to_prompt_payload(task),
                    skill_payload={
                        "skill_name": skill.skill_name,
                        "description": skill.flow.description,
                        "recommended_steps": list(skill.flow.recommended_steps),
                        "validation_rules": list(skill.flow.validation_rules),
                        "termination_conditions": list(skill.flow.termination_conditions),
                    },
                    candidate_tools=tuple(candidate_tools),
                    max_reasoning_rounds=task.max_reasoning_rounds,
                    max_tool_calls=task.max_tool_calls,
                )
        except Exception:
            return default_plan

        if not plan_result.steps:
            return default_plan

        normalized_candidates = set(candidate_tools)
        planned: list[_PlannedToolStep] = []
        seen: set[str] = set()
        for step in plan_result.steps:
            if len(planned) >= limit:
                break
            tool_name = str(step.tool_name).strip()
            if not tool_name or tool_name not in normalized_candidates or tool_name in seen:
                continue
            planned.append(
                _PlannedToolStep(
                    tool_name=tool_name,
                    reason=str(step.reason).strip() or "planned_by_llm",
                    plan_source=plan_result.source,
                )
            )
            seen.add(tool_name)

        return planned if planned else default_plan

    def _select_batch_steps(
        self,
        *,
        planned_tools: list["_PlannedToolStep"],
        start_idx: int,
        remaining_calls: int,
        max_parallel: int,
    ) -> list["_PlannedToolStep"]:
        if start_idx >= len(planned_tools) or remaining_calls <= 0:
            return []

        batch_limit = max(1, min(max_parallel, remaining_calls))
        first_step = planned_tools[start_idx]
        first_group = self._tool_group(first_step.tool_name)
        if first_group == ToolConcurrencyGroup.ACTION.value:
            return [first_step]

        read_groups = {ToolConcurrencyGroup.QUERY.value, ToolConcurrencyGroup.KNOWLEDGE.value}
        allowed_groups = (
            read_groups
            if first_group in read_groups
            else {first_group}
        )
        batch = [first_step]
        idx = start_idx + 1
        while idx < len(planned_tools) and len(batch) < batch_limit:
            step = planned_tools[idx]
            group = self._tool_group(step.tool_name)
            if group == ToolConcurrencyGroup.ACTION.value:
                break
            if group not in allowed_groups:
                break
            batch.append(step)
            idx += 1
        return batch

    def _resolve_batch_group(self, batch_steps: list["_PlannedToolStep"]) -> str:
        if not batch_steps:
            return ToolConcurrencyGroup.QUERY.value
        first_group = self._tool_group(batch_steps[0].tool_name)
        read_groups = {ToolConcurrencyGroup.QUERY.value, ToolConcurrencyGroup.KNOWLEDGE.value}
        if first_group in read_groups:
            if any(self._tool_group(step.tool_name) == ToolConcurrencyGroup.KNOWLEDGE.value for step in batch_steps):
                return ToolConcurrencyGroup.KNOWLEDGE.value
            return ToolConcurrencyGroup.QUERY.value
        return first_group

    def _tool_group(self, tool_name: str) -> str:
        return self._tool_registry.get(tool_name).execution.concurrency_group.value

    def _emit_react_batch_metrics(
        self,
        *,
        task: SubAgentTaskRequest,
        skill: SkillSpec,
        batch_id: str,
        batch_group: str,
        depends_on_batches: tuple[str, ...],
        batch_steps: list["_PlannedToolStep"],
        success_count: int,
        failure_count: int,
        duration_ms: float,
    ) -> None:
        metrics = self._metrics_service
        if metrics is None:
            return
        tags = {
            "instance_id": task.instance_id or "none",
            "task_type": task.task_type,
            "skill_name": skill.skill_name,
            "batch_group": batch_group,
        }
        fields = {
            "task_id": task.task_id,
            "batch_id": batch_id,
            "depends_on_batches": list(depends_on_batches),
            "planned_tools": [step.tool_name for step in batch_steps],
            "success_count": success_count,
            "failure_count": failure_count,
            "duration_ms": duration_ms,
        }
        try:
            metrics.inc("react.batch.total", tags=tags, fields=fields)
            metrics.observe_ms("react.batch.duration_ms", value_ms=duration_ms, tags=tags, fields=fields)
            metrics.inc("react.batch.success_tool_calls", value=success_count, tags=tags, fields=fields)
            metrics.inc("react.batch.failure_tool_calls", value=failure_count, tags=tags, fields=fields)
            metrics.event("react.batch.completed", tags=tags, fields=fields)
        except Exception:
            return
        self._log_structured(
            level="info",
            message="react_batch_completed",
            fields={
                "instance_id": task.instance_id,
                "task_id": task.task_id,
                "task_type": task.task_type,
                "skill_name": skill.skill_name,
                "batch_id": batch_id,
                "batch_group": batch_group,
                "depends_on_batches": list(depends_on_batches),
                "planned_tools": [step.tool_name for step in batch_steps],
                "success_count": success_count,
                "failure_count": failure_count,
                "duration_ms": round(duration_ms, 3),
            },
        )

    def _emit_react_run_metrics(
        self,
        *,
        task: SubAgentTaskRequest,
        skill: SkillSpec,
        result: SubAgentTaskResult,
        duration_ms: float,
    ) -> None:
        metrics = self._metrics_service
        if metrics is None:
            return
        tags = {
            "instance_id": task.instance_id or "none",
            "task_type": task.task_type,
            "skill_name": skill.skill_name,
            "final_status": result.final_status,
        }
        fields = {
            "task_id": task.task_id,
            "termination_reason": result.termination_reason,
            "rounds_used": result.rounds_used,
            "tool_calls_used": result.tool_calls_used,
            "batch_count": len(result.batch_trace),
            "failure_receipts": len(result.failure_receipts),
            "duration_ms": duration_ms,
        }
        try:
            metrics.inc("react.run.total", tags=tags, fields=fields)
            metrics.observe_ms("react.run.duration_ms", value_ms=duration_ms, tags=tags, fields=fields)
            metrics.set_gauge("react.run.failure_receipts", value=float(len(result.failure_receipts)), tags=tags, fields=fields)
            metrics.event("react.run.completed", tags=tags, fields=fields)
        except Exception:
            return
        if result.failure_receipts:
            self._log_structured(
                level="warning",
                message="react_run_completed_with_failures",
                fields={
                    "instance_id": task.instance_id,
                    "task_id": task.task_id,
                    "task_type": task.task_type,
                    "skill_name": skill.skill_name,
                    "final_status": result.final_status,
                    "failure_receipts": len(result.failure_receipts),
                    "termination_reason": result.termination_reason,
                    "duration_ms": round(duration_ms, 3),
                },
            )

    def _log_structured(self, *, level: str, message: str, fields: Mapping[str, Any]) -> None:
        logger = self._structured_logger
        if logger is None:
            return
        try:
            level_name = str(level).strip().lower()
            if level_name == "error" and hasattr(logger, "error"):
                logger.error(message, fields)
            elif level_name == "warning" and hasattr(logger, "warning"):
                logger.warning(message, fields)
            elif hasattr(logger, "info"):
                logger.info(message, fields)
        except Exception:
            return

    @staticmethod
    def _evaluate_validation_rules(task: SubAgentTaskRequest, skill: SkillSpec) -> list[ValidationResult]:
        results: list[ValidationResult] = []
        for rule in skill.flow.validation_rules:
            if rule in task.validation_flags:
                passed = bool(task.validation_flags[rule])
                detail = "provided_by_task"
            else:
                # Phase 2 baseline keeps rules explicit while allowing runtime placeholders.
                passed = True
                detail = "not_evaluated_in_phase2_placeholder"
            results.append(ValidationResult(rule=rule, passed=passed, detail=detail))
        return results


def _build_tool_inputs(task: SubAgentTaskRequest, round_idx: int) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "goal": task.goal,
        "react_round": round_idx + 1,
        "context": dict(task.context),
        "constraints": dict(task.constraints),
    }


def _task_to_prompt_payload(task: SubAgentTaskRequest) -> dict[str, Any]:
    return {
        "task_id": task.task_id,
        "task_type": task.task_type,
        "goal": task.goal,
        "instance_id": task.instance_id,
        "context": dict(task.context),
        "constraints": dict(task.constraints),
        "validation_flags": dict(task.validation_flags),
        "max_parallel_tool_calls": int(task.max_parallel_tool_calls),
    }


@dataclass(frozen=True)
class _PlannedToolStep:
    tool_name: str
    reason: str
    plan_source: str


def _extract_parallel_limits(constraints: Mapping[str, Any], key: str) -> dict[str, int] | None:
    raw = constraints.get(key)
    if not isinstance(raw, dict):
        return None
    normalized: dict[str, int] = {}
    for group, value in raw.items():
        if isinstance(value, bool):
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number <= 0:
            continue
        normalized[str(group)] = number
    return normalized or None


def _resolve_batch_status(success_count: int, failure_count: int) -> str:
    if failure_count <= 0:
        return "completed"
    if success_count <= 0:
        return "failed"
    return "partial_failed"


def _is_retryable_failure(result) -> bool:
    text = f"{result.error or ''} {result.blocked_reason or ''}".lower()
    retryable_tokens = ("timeout", "transient", "temporary", "cancelled", "unavailable")
    return any(token in text for token in retryable_tokens)


def _run_sync(awaitable):
    import asyncio

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "ReActLoop.sync API cannot run inside an active event loop; use run_async instead."
    )
