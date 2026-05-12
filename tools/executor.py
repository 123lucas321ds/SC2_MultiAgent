from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
import inspect
from time import perf_counter
from typing import Any, Awaitable, Callable, Mapping

from .registry import ToolRegistry
from .schemas import ToolConcurrencyGroup, ToolExecutionMode

ToolHandlerResult = Mapping[str, Any] | Awaitable[Mapping[str, Any]]
ToolHandler = Callable[[str | None, Mapping[str, Any]], ToolHandlerResult]


@dataclass(frozen=True)
class ToolExecutionRequest:
    tool_name: str
    inputs: Mapping[str, Any] = field(default_factory=dict)
    instance_id: str | None = None
    task_id: str | None = None
    agent_id: str | None = None


@dataclass(frozen=True)
class ToolExecutionResult:
    success: bool
    output: Mapping[str, Any] | None = None
    error: str | None = None
    blocked_reason: str | None = None


class ToolExecutor:
    """
    Thin execution layer used in Phase 1.

    Access control is currently enforced through skill-level static allowlists.
    """

    def __init__(
        self,
        registry: ToolRegistry,
        metrics_service: Any | None = None,
        structured_logger: Any | None = None,
    ) -> None:
        self._registry = registry
        self._handlers: dict[str, ToolHandler] = {}
        self._metrics_service = metrics_service
        self._structured_logger = structured_logger

    def register_handler(self, tool_name: str, handler: ToolHandler) -> None:
        # Validate early so handler registration fails fast for unknown tools.
        self._registry.get(tool_name)
        self._handlers[tool_name] = handler

    async def execute_async(
        self,
        request: ToolExecutionRequest,
        allowed_tools: set[str] | None = None,
    ) -> ToolExecutionResult:
        prepared = self._prepare_request(request=request, allowed_tools=allowed_tools)
        if prepared.error_result is not None:
            return prepared.error_result
        return await self._execute_prepared_async(request=request, prepared=prepared)

    def execute(
        self,
        request: ToolExecutionRequest,
        allowed_tools: set[str] | None = None,
    ) -> ToolExecutionResult:
        return _run_sync(self.execute_async(request=request, allowed_tools=allowed_tools))

    async def execute_many_async(
        self,
        requests: list[ToolExecutionRequest],
        allowed_tools: set[str] | None = None,
        max_parallel: int = 4,
        skill_parallel_limits: Mapping[str, int] | None = None,
        instance_parallel_limits: Mapping[str, int] | None = None,
        cancel_on_fatal: bool = False,
        partial_success: bool = True,
    ) -> list[ToolExecutionResult]:
        if not requests:
            return []
        batch_started = perf_counter()
        prepared_items: list[tuple[int, ToolExecutionRequest, _PreparedRequest]] = []
        results: list[ToolExecutionResult | None] = [None] * len(requests)

        for idx, request in enumerate(requests):
            prepared = self._prepare_request(request=request, allowed_tools=allowed_tools)
            if prepared.error_result is not None:
                results[idx] = prepared.error_result
                continue
            prepared_items.append((idx, request, prepared))

        if not prepared_items:
            return [
                result if result is not None else ToolExecutionResult(success=False, error="internal_empty_result")
                for result in results
            ]

        has_action = any(item[2].concurrency_group == ToolConcurrencyGroup.ACTION.value for item in prepared_items)
        # Keep action tools strictly serialized in one batch to avoid control-race side effects.
        effective_max_parallel = 1 if has_action else max(1, int(max_parallel))

        if len(prepared_items) == 1 or effective_max_parallel <= 1 or not partial_success:
            await self._execute_many_sequential_async(
                prepared_items=prepared_items,
                results=results,
                cancel_on_fatal=cancel_on_fatal,
                partial_success=partial_success,
            )
        else:
            await self._execute_many_parallel_async(
                prepared_items=prepared_items,
                results=results,
                max_parallel=effective_max_parallel,
                skill_parallel_limits=skill_parallel_limits,
                instance_parallel_limits=instance_parallel_limits,
                cancel_on_fatal=cancel_on_fatal,
            )

        final_results = [
            result if result is not None else ToolExecutionResult(success=False, error="internal_empty_result")
            for result in results
        ]
        batch_duration_ms = (perf_counter() - batch_started) * 1000.0
        self._emit_batch_metrics(
            requests=requests,
            prepared_items=prepared_items,
            results=final_results,
            duration_ms=batch_duration_ms,
            max_parallel=max_parallel,
            cancel_on_fatal=cancel_on_fatal,
            partial_success=partial_success,
        )
        return final_results

    def execute_many(
        self,
        requests: list[ToolExecutionRequest],
        allowed_tools: set[str] | None = None,
        max_parallel: int = 4,
        skill_parallel_limits: Mapping[str, int] | None = None,
        instance_parallel_limits: Mapping[str, int] | None = None,
        cancel_on_fatal: bool = False,
        partial_success: bool = True,
    ) -> list[ToolExecutionResult]:
        return _run_sync(
            self.execute_many_async(
                requests=requests,
                allowed_tools=allowed_tools,
                max_parallel=max_parallel,
                skill_parallel_limits=skill_parallel_limits,
                instance_parallel_limits=instance_parallel_limits,
                cancel_on_fatal=cancel_on_fatal,
                partial_success=partial_success,
            )
        )

    async def _execute_many_sequential_async(
        self,
        *,
        prepared_items: list[tuple[int, ToolExecutionRequest, "_PreparedRequest"]],
        results: list[ToolExecutionResult | None],
        cancel_on_fatal: bool,
        partial_success: bool,
    ) -> None:
        skip_reason: str | None = None
        for idx, request, prepared in prepared_items:
            if skip_reason is not None:
                results[idx] = ToolExecutionResult(success=False, blocked_reason=skip_reason)
                continue
            output = await self._execute_prepared_async(request=request, prepared=prepared)
            results[idx] = output
            if output.success:
                continue
            if cancel_on_fatal:
                skip_reason = "skipped_due_to_fatal_error"
                continue
            if not partial_success:
                skip_reason = "skipped_due_to_partial_success_disabled"

    async def _execute_many_parallel_async(
        self,
        *,
        prepared_items: list[tuple[int, ToolExecutionRequest, "_PreparedRequest"]],
        results: list[ToolExecutionResult | None],
        max_parallel: int,
        skill_parallel_limits: Mapping[str, int] | None,
        instance_parallel_limits: Mapping[str, int] | None,
        cancel_on_fatal: bool,
    ) -> None:
        global_semaphore = asyncio.Semaphore(max(1, int(max_parallel)))
        group_limits = self._resolve_group_limits(
            prepared_items=prepared_items,
            max_parallel=max_parallel,
            skill_parallel_limits=skill_parallel_limits,
            instance_parallel_limits=instance_parallel_limits,
        )
        group_semaphores = {
            group: asyncio.Semaphore(limit)
            for group, limit in group_limits.items()
        }

        async def _run_one(
            idx: int,
            request: ToolExecutionRequest,
            prepared: "_PreparedRequest",
        ) -> tuple[int, ToolExecutionResult]:
            group = prepared.concurrency_group
            group_semaphore = group_semaphores[group]
            async with global_semaphore:
                async with group_semaphore:
                    try:
                        output = await self._execute_prepared_async(request=request, prepared=prepared)
                    except Exception as exc:  # pragma: no cover
                        output = ToolExecutionResult(success=False, error=str(exc))
            return idx, output

        tasks = {
            idx: asyncio.create_task(_run_one(idx=idx, request=request, prepared=prepared))
            for idx, request, prepared in prepared_items
        }
        task_by_index = {idx: task for idx, task in tasks.items()}
        index_by_task = {task: idx for idx, task in task_by_index.items()}
        fatal_triggered = False
        pending = set(index_by_task.keys())
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for completed in done:
                idx = index_by_task[completed]
                if fatal_triggered and completed.cancelled():
                    results[idx] = ToolExecutionResult(success=False, blocked_reason="cancelled_due_to_fatal_error")
                    continue
                try:
                    out_idx, output = completed.result()
                except asyncio.CancelledError:
                    results[idx] = ToolExecutionResult(success=False, blocked_reason="cancelled_due_to_fatal_error")
                    continue
                except Exception as exc:  # pragma: no cover
                    results[idx] = ToolExecutionResult(success=False, error=str(exc))
                    output = results[idx]
                    out_idx = idx
                results[out_idx] = output
                if cancel_on_fatal and not output.success and not fatal_triggered:
                    fatal_triggered = True
                    for pending_task in pending:
                        pending_task.cancel()

        for idx, task in task_by_index.items():
            if results[idx] is not None:
                continue
            if task.cancelled():
                results[idx] = ToolExecutionResult(success=False, blocked_reason="cancelled_due_to_fatal_error")
                continue
            if task.done():
                try:
                    _, output = task.result()
                except Exception as exc:  # pragma: no cover
                    output = ToolExecutionResult(success=False, error=str(exc))
                results[idx] = output

    def _resolve_group_limits(
        self,
        *,
        prepared_items: list[tuple[int, ToolExecutionRequest, "_PreparedRequest"]],
        max_parallel: int,
        skill_parallel_limits: Mapping[str, int] | None,
        instance_parallel_limits: Mapping[str, int] | None,
    ) -> dict[str, int]:
        requested_counts: dict[str, int] = {}
        for _, _, prepared in prepared_items:
            group = prepared.concurrency_group
            requested_counts[group] = requested_counts.get(group, 0) + 1

        normalized_skill_limits = _normalize_limit_mapping(skill_parallel_limits)
        normalized_instance_limits = _normalize_limit_mapping(instance_parallel_limits)
        global_cap = max(1, int(max_parallel))

        limits: dict[str, int] = {}
        for group, count in requested_counts.items():
            cap = min(global_cap, count)
            skill_cap = normalized_skill_limits.get(group)
            if skill_cap is not None:
                cap = min(cap, skill_cap)
            instance_cap = normalized_instance_limits.get(group)
            if instance_cap is not None:
                cap = min(cap, instance_cap)
            if group == ToolConcurrencyGroup.ACTION.value:
                cap = 1
            limits[group] = max(1, cap)
        return limits

    def _prepare_request(
        self,
        request: ToolExecutionRequest,
        allowed_tools: set[str] | None,
    ) -> "_PreparedRequest":
        if allowed_tools is not None and request.tool_name not in allowed_tools:
            return _PreparedRequest(
                error_result=ToolExecutionResult(
                    success=False,
                    blocked_reason=f"tool not in allowed set: {request.tool_name}",
                )
            )
        try:
            spec = self._registry.get(request.tool_name)
        except KeyError as exc:
            return _PreparedRequest(error_result=ToolExecutionResult(success=False, error=str(exc)))

        if spec.scope.value == "instance" and not request.instance_id:
            return _PreparedRequest(
                error_result=ToolExecutionResult(
                    success=False,
                    blocked_reason="instance-scoped tool requires instance_id",
                )
            )

        handler = self._handlers.get(request.tool_name)
        if handler is None:
            return _PreparedRequest(
                error_result=ToolExecutionResult(
                    success=False,
                    error=f"tool handler not registered: {request.tool_name}",
                )
            )
        return _PreparedRequest(
            handler=handler,
            spec_scope=spec.scope.value,
            run_in_thread=spec.execution.execution_mode == ToolExecutionMode.THREAD_BRIDGE,
            execution_mode=spec.execution.execution_mode.value,
            concurrency_group=spec.execution.concurrency_group.value,
            timeout_ms=spec.execution.timeout_ms,
            error_result=None,
        )

    async def _execute_prepared_async(
        self,
        request: ToolExecutionRequest,
        prepared: "_PreparedRequest",
    ) -> ToolExecutionResult:
        if prepared.error_result is not None:
            return prepared.error_result
        assert prepared.handler is not None
        started = perf_counter()

        async def _invoke() -> Mapping[str, Any]:
            if prepared.run_in_thread:
                return await asyncio.to_thread(
                    _call_sync_handler,
                    prepared.handler,
                    request.instance_id,
                    request.inputs,
                )
            output = prepared.handler(request.instance_id, request.inputs)
            if inspect.isawaitable(output):
                output = await output
            return output

        try:
            if prepared.timeout_ms and prepared.timeout_ms > 0:
                output = await asyncio.wait_for(_invoke(), timeout=prepared.timeout_ms / 1000.0)
            else:
                output = await _invoke()
            result = ToolExecutionResult(success=True, output=output)
        except asyncio.TimeoutError:
            result = ToolExecutionResult(
                success=False,
                error=f"tool_timeout:{prepared.timeout_ms}ms",
            )
        except Exception as exc:  # pragma: no cover
            result = ToolExecutionResult(success=False, error=str(exc))
        duration_ms = (perf_counter() - started) * 1000.0
        self._emit_tool_call_metrics(
            request=request,
            prepared=prepared,
            result=result,
            duration_ms=duration_ms,
        )
        return result

    def _emit_tool_call_metrics(
        self,
        *,
        request: ToolExecutionRequest,
        prepared: "_PreparedRequest",
        result: ToolExecutionResult,
        duration_ms: float,
    ) -> None:
        metrics = self._metrics_service
        if metrics is None:
            return
        tags = {
            "tool_name": request.tool_name,
            "group": prepared.concurrency_group,
            "execution_mode": prepared.execution_mode,
            "scope": prepared.spec_scope or "unknown",
            "instance_id": request.instance_id or "none",
            "agent_id": request.agent_id or "none",
        }
        fields = {
            "task_id": request.task_id,
            "duration_ms": duration_ms,
            "blocked_reason": result.blocked_reason,
            "error": result.error,
        }
        try:
            metrics.inc("tool.call.total", tags=tags, fields=fields)
            metrics.observe_ms("tool.call.duration_ms", value_ms=duration_ms, tags=tags, fields=fields)
            if result.success:
                metrics.inc("tool.call.success.count", tags=tags, fields=fields)
            else:
                metrics.inc("tool.call.failure.count", tags=tags, fields=fields)
                if _is_timeout_error(result.error):
                    metrics.inc("tool.call.timeout.count", tags=tags, fields=fields)
                if result.blocked_reason:
                    metrics.inc("tool.call.blocked.count", tags=tags, fields=fields)
                metrics.event("tool.call.failed", tags=tags, fields=fields)
        except Exception:
            return

        if not result.success:
            self._log_structured(
                level="warning",
                message="tool_call_failed",
                fields={
                    "tool_name": request.tool_name,
                    "instance_id": request.instance_id,
                    "task_id": request.task_id,
                    "agent_id": request.agent_id,
                    "error": result.error,
                    "blocked_reason": result.blocked_reason,
                    "duration_ms": round(duration_ms, 3),
                },
            )

    def _emit_batch_metrics(
        self,
        *,
        requests: list[ToolExecutionRequest],
        prepared_items: list[tuple[int, ToolExecutionRequest, "_PreparedRequest"]],
        results: list[ToolExecutionResult],
        duration_ms: float,
        max_parallel: int,
        cancel_on_fatal: bool,
        partial_success: bool,
    ) -> None:
        metrics = self._metrics_service
        if metrics is None:
            return
        groups = sorted({prepared.concurrency_group for _, _, prepared in prepared_items})
        success_count = sum(1 for item in results if item.success)
        failed_count = len(results) - success_count
        blocked_count = sum(1 for item in results if item.blocked_reason)
        tags = {
            "instance_id": requests[0].instance_id or "none",
            "agent_id": requests[0].agent_id or "none",
            "groups": ",".join(groups) if groups else "unknown",
        }
        fields = {
            "size": len(requests),
            "success_count": success_count,
            "failed_count": failed_count,
            "blocked_count": blocked_count,
            "max_parallel": int(max_parallel),
            "cancel_on_fatal": bool(cancel_on_fatal),
            "partial_success": bool(partial_success),
            "task_id": requests[0].task_id if requests else None,
        }
        try:
            metrics.inc("tool.batch.total", tags=tags, fields=fields)
            metrics.observe_ms("tool.batch.duration_ms", value_ms=duration_ms, tags=tags, fields=fields)
            metrics.inc("tool.batch.success_tool_calls", value=success_count, tags=tags, fields=fields)
            metrics.inc("tool.batch.failed_tool_calls", value=failed_count, tags=tags, fields=fields)
            if blocked_count:
                metrics.inc("tool.batch.blocked_tool_calls", value=blocked_count, tags=tags, fields=fields)
            metrics.event("tool.batch.completed", tags=tags, fields=fields)
        except Exception:
            return

        self._log_structured(
            level="info",
            message="tool_batch_completed",
            fields={
                "instance_id": requests[0].instance_id if requests else None,
                "task_id": requests[0].task_id if requests else None,
                "agent_id": requests[0].agent_id if requests else None,
                "groups": groups,
                "size": len(requests),
                "success_count": success_count,
                "failed_count": failed_count,
                "blocked_count": blocked_count,
                "duration_ms": round(duration_ms, 3),
                "cancel_on_fatal": bool(cancel_on_fatal),
                "partial_success": bool(partial_success),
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


@dataclass(frozen=True)
class _PreparedRequest:
    handler: ToolHandler | None = None
    spec_scope: str | None = None
    run_in_thread: bool = False
    execution_mode: str = ToolExecutionMode.THREAD_BRIDGE.value
    concurrency_group: str = ToolConcurrencyGroup.QUERY.value
    timeout_ms: int | None = None
    error_result: ToolExecutionResult | None = None


def _call_sync_handler(
    handler: ToolHandler,
    instance_id: str | None,
    inputs: Mapping[str, Any],
) -> Mapping[str, Any]:
    output = handler(instance_id, inputs)
    if inspect.isawaitable(output):
        return asyncio.run(output)
    return output


def _run_sync(awaitable):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "ToolExecutor sync API cannot run inside an active event loop; "
        "use execute_async / execute_many_async instead."
    )


def _normalize_limit_mapping(raw: Mapping[str, int] | None) -> dict[str, int]:
    if raw is None:
        return {}
    normalized: dict[str, int] = {}
    for key, value in raw.items():
        if isinstance(value, bool):
            continue
        try:
            number = int(value)
        except (TypeError, ValueError):
            continue
        if number <= 0:
            continue
        normalized[str(key)] = number
    return normalized


def _is_timeout_error(error: str | None) -> bool:
    if not error:
        return False
    return "timeout" in error.lower()
