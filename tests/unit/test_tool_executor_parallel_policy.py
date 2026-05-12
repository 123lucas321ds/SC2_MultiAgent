from __future__ import annotations

import asyncio
import unittest

from tools.executor import ToolExecutionRequest, ToolExecutor
from tools.registry import ToolRegistry
from tools.schemas import (
    ToolCategory,
    ToolConcurrencyGroup,
    ToolExecutionContract,
    ToolExecutionMode,
    ToolRiskLevel,
    ToolScope,
    ToolSource,
    ToolSpec,
)


def _make_spec(name: str, category: ToolCategory, group: ToolConcurrencyGroup) -> ToolSpec:
    return ToolSpec(
        name=name,
        source=ToolSource.LEGACY,
        category=category,
        scope=ToolScope.SHARED,
        risk_level=ToolRiskLevel.LOW,
        description=f"{name} test tool",
        side_effect="none",
        wraps=(),
        input_schema={"type": "object"},
        output_schema={"type": "object"},
        tags=(),
        preconditions=(),
        notes=None,
        execution=ToolExecutionContract(
            execution_mode=ToolExecutionMode.ASYNC,
            concurrency_group=group,
            timeout_ms=5000,
            retry_policy=ToolExecutionContract.defaults_for_category(category).retry_policy,
            idempotent=(group != ToolConcurrencyGroup.ACTION),
        ),
    )


class _Probe:
    def __init__(self) -> None:
        self.current = 0
        self.max_seen = 0

    async def work(self, delay: float = 0.05, fail: bool = False) -> dict[str, object]:
        self.current += 1
        self.max_seen = max(self.max_seen, self.current)
        try:
            await asyncio.sleep(delay)
            if fail:
                raise RuntimeError("forced_failure")
            return {"ok": True}
        finally:
            self.current -= 1


class TestToolExecutorParallelPolicy(unittest.IsolatedAsyncioTestCase):
    async def test_skill_parallel_limits_cap_query_group(self) -> None:
        registry = ToolRegistry()
        registry.register(_make_spec("q1", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        registry.register(_make_spec("q2", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        executor = ToolExecutor(registry)
        probe = _Probe()
        executor.register_handler("q1", lambda *_: probe.work(delay=0.05))
        executor.register_handler("q2", lambda *_: probe.work(delay=0.05))

        results = await executor.execute_many_async(
            requests=[
                ToolExecutionRequest(tool_name="q1"),
                ToolExecutionRequest(tool_name="q2"),
            ],
            max_parallel=4,
            skill_parallel_limits={"query": 1},
        )
        self.assertTrue(all(item.success for item in results))
        self.assertEqual(probe.max_seen, 1)

    async def test_action_group_forces_batch_serialization(self) -> None:
        registry = ToolRegistry()
        registry.register(_make_spec("q1", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        registry.register(_make_spec("a1", ToolCategory.PRIMITIVE_ACTION, ToolConcurrencyGroup.ACTION))
        executor = ToolExecutor(registry)
        probe = _Probe()
        executor.register_handler("q1", lambda *_: probe.work(delay=0.05))
        executor.register_handler("a1", lambda *_: probe.work(delay=0.05))

        results = await executor.execute_many_async(
            requests=[
                ToolExecutionRequest(tool_name="a1"),
                ToolExecutionRequest(tool_name="q1"),
            ],
            max_parallel=8,
        )
        self.assertTrue(all(item.success for item in results))
        self.assertEqual(probe.max_seen, 1)

    async def test_cancel_on_fatal_cancels_pending_parallel_tasks(self) -> None:
        registry = ToolRegistry()
        registry.register(_make_spec("fail", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        registry.register(_make_spec("slow1", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        registry.register(_make_spec("slow2", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        executor = ToolExecutor(registry)

        async def _fail_handler(*_):
            await asyncio.sleep(0.01)
            raise RuntimeError("fatal")

        async def _slow_handler(*_):
            await asyncio.sleep(0.2)
            return {"ok": True}

        executor.register_handler("fail", _fail_handler)
        executor.register_handler("slow1", _slow_handler)
        executor.register_handler("slow2", _slow_handler)

        results = await executor.execute_many_async(
            requests=[
                ToolExecutionRequest(tool_name="fail"),
                ToolExecutionRequest(tool_name="slow1"),
                ToolExecutionRequest(tool_name="slow2"),
            ],
            max_parallel=3,
            cancel_on_fatal=True,
        )
        self.assertFalse(results[0].success)
        cancelled_or_failed = [
            item for item in results[1:] if item.blocked_reason == "cancelled_due_to_fatal_error" or not item.success
        ]
        self.assertGreaterEqual(len(cancelled_or_failed), 1)

    async def test_partial_success_false_skips_following_requests(self) -> None:
        registry = ToolRegistry()
        registry.register(_make_spec("fail", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        registry.register(_make_spec("next", ToolCategory.GAME_BASIC_QUERY, ToolConcurrencyGroup.QUERY))
        executor = ToolExecutor(registry)

        async def _fail_handler(*_):
            raise RuntimeError("fail")

        async def _next_handler(*_):
            await asyncio.sleep(0.05)
            return {"ok": True}

        executor.register_handler("fail", _fail_handler)
        executor.register_handler("next", _next_handler)

        results = await executor.execute_many_async(
            requests=[
                ToolExecutionRequest(tool_name="fail"),
                ToolExecutionRequest(tool_name="next"),
            ],
            max_parallel=4,
            partial_success=False,
        )
        self.assertFalse(results[0].success)
        self.assertFalse(results[1].success)
        self.assertEqual(results[1].blocked_reason, "skipped_due_to_partial_success_disabled")


if __name__ == "__main__":
    unittest.main()

