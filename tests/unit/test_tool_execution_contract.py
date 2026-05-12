from __future__ import annotations

import asyncio
from pathlib import Path
import unittest

from tools.executor import ToolExecutionRequest, ToolExecutor
from tools.registry import ToolRegistry
from tools.schemas import (
    ToolCategory,
    ToolExecutionContract,
    ToolExecutionMode,
    ToolManifest,
    ToolRiskLevel,
    ToolRetryPolicy,
    ToolScope,
    ToolSource,
    ToolSpec,
)


class TestToolExecutionContract(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]

    def test_manifest_execution_defaults_are_loaded(self) -> None:
        registry = ToolRegistry()
        registry.load_manifests_dir(self.root / "tools" / "manifests")

        basic_spec = registry.get("botai_can_afford")
        self.assertEqual(basic_spec.execution.execution_mode.value, "thread_bridge")
        self.assertEqual(basic_spec.execution.concurrency_group.value, "query")
        self.assertEqual(basic_spec.execution.timeout_ms, 8000)
        self.assertTrue(basic_spec.execution.idempotent)

        action_spec = registry.get("botai_build")
        self.assertEqual(action_spec.execution.execution_mode.value, "thread_bridge")
        self.assertEqual(action_spec.execution.concurrency_group.value, "action")
        self.assertEqual(action_spec.execution.timeout_ms, 15000)
        self.assertFalse(action_spec.execution.idempotent)

        knowledge_spec = registry.get("knowledge_query_unit_profile")
        self.assertEqual(knowledge_spec.execution.execution_mode.value, "async")
        self.assertEqual(knowledge_spec.execution.concurrency_group.value, "knowledge")
        self.assertEqual(knowledge_spec.execution.retry_policy.max_retries, 1)
        self.assertTrue(knowledge_spec.execution.idempotent)

    def test_tool_level_execution_override_merges_with_manifest_defaults(self) -> None:
        manifest = ToolManifest.from_dict(
            {
                "config_name": "test_contract_manifest",
                "version": "1.0.0",
                "tool_group": "game_basic_query",
                "description": "test",
                "execution_defaults": {
                    "execution_mode": "thread_bridge",
                    "concurrency_group": "query",
                    "timeout_ms": 5000,
                    "retry_policy": {"max_retries": 0, "backoff_ms": 0, "retry_on": []},
                    "idempotent": True,
                },
                "tools": [
                    {
                        "name": "test_tool",
                        "source": "legacy",
                        "category": "game_basic_query",
                        "scope": "shared",
                        "risk_level": "low",
                        "description": "test tool",
                        "side_effect": "none",
                        "wraps": [],
                        "input_schema": {"type": "object"},
                        "output_schema": {"type": "object"},
                        "tags": [],
                        "preconditions": [],
                        "execution": {
                            "timeout_ms": 1200,
                            "retry_policy": {"max_retries": 1, "backoff_ms": 50, "retry_on": ["transient"]},
                        },
                    }
                ],
            }
        )
        spec = manifest.tools[0]
        self.assertEqual(spec.execution.execution_mode.value, "thread_bridge")
        self.assertEqual(spec.execution.concurrency_group.value, "query")
        self.assertEqual(spec.execution.timeout_ms, 1200)
        self.assertEqual(spec.execution.retry_policy.max_retries, 1)
        self.assertEqual(spec.execution.retry_policy.backoff_ms, 50)
        self.assertEqual(spec.execution.retry_policy.retry_on, ("transient",))
        self.assertTrue(spec.execution.idempotent)

    def test_executor_uses_execution_timeout(self) -> None:
        registry = ToolRegistry()
        registry.register(
            ToolSpec(
                name="slow_async_tool",
                source=ToolSource.LEGACY,
                category=ToolCategory.GAME_BASIC_QUERY,
                scope=ToolScope.SHARED,
                risk_level=ToolRiskLevel.LOW,
                description="slow test tool",
                side_effect="none",
                wraps=(),
                input_schema={"type": "object"},
                output_schema={"type": "object"},
                tags=(),
                preconditions=(),
                notes=None,
                execution=ToolExecutionContract(
                    execution_mode=ToolExecutionMode.ASYNC,
                    concurrency_group=ToolExecutionContract.defaults_for_category(
                        ToolCategory.GAME_BASIC_QUERY
                    ).concurrency_group,
                    timeout_ms=20,
                    retry_policy=ToolRetryPolicy(),
                    idempotent=True,
                ),
            )
        )
        executor = ToolExecutor(registry=registry)

        async def _slow_handler(instance_id, inputs):
            await asyncio.sleep(0.1)
            return {"ok": True}

        executor.register_handler("slow_async_tool", _slow_handler)
        result = executor.execute(
            ToolExecutionRequest(
                tool_name="slow_async_tool",
                inputs={},
                instance_id=None,
            )
        )
        self.assertFalse(result.success)
        self.assertEqual(result.error, "tool_timeout:20ms")


if __name__ == "__main__":
    unittest.main()

