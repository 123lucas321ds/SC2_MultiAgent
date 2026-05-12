from __future__ import annotations

from dataclasses import dataclass
import json
from pathlib import Path
import unittest

from agents.message_schema import SubAgentTaskRequest
from agents.subagent_runtime import SubAgentRuntime
from skills.registry import SkillRegistry
from tools.executor import ToolExecutor
from tools.registry import ToolRegistry


@dataclass(frozen=True)
class _FakePlanStep:
    tool_name: str
    reason: str


@dataclass(frozen=True)
class _FakePlanResult:
    steps: tuple[_FakePlanStep, ...]
    source: str


class _FakeLLMService:
    def plan_tools_for_react(self, **kwargs):
        return _FakePlanResult(
            steps=(
                _FakePlanStep(tool_name="botai_can_afford", reason="check preconditions first"),
            ),
            source="fake_llm",
        )


class TestPhase2Runtime(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]
        cls.tool_registry = ToolRegistry()
        cls.tool_registry.load_manifests_dir(cls.root / "tools" / "manifests")
        cls.tool_executor = ToolExecutor(cls.tool_registry)
        for tool_name in cls.tool_registry.list_names():
            cls.tool_executor.register_handler(tool_name, cls._mock_handler(tool_name))

        cls.skill_registry = SkillRegistry(tool_registry=cls.tool_registry)
        cls.skill_registry.load_from_dirs(
            cls.root / "skills" / "definitions" / "flows",
            cls.root / "skills" / "definitions" / "tool_lists",
        )
        cls.runtime = SubAgentRuntime(
            tool_registry=cls.tool_registry,
            skill_registry=cls.skill_registry,
            tool_executor=cls.tool_executor,
        )

    @staticmethod
    def _mock_handler(tool_name: str):
        def _handler(instance_id: str | None, inputs: dict):
            return {
                "ok": True,
                "tool_name": tool_name,
                "instance_id": instance_id,
                "react_round": inputs.get("react_round"),
            }

        return _handler

    def test_manifests_load_and_static_knowledge_manifest_is_available(self) -> None:
        static_manifest_path = self.root / "tools" / "manifests" / "static_knowledge_query_tools.json"
        with static_manifest_path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
        self.assertIn(payload["status"], {"partial", "active"})
        self.assertGreaterEqual(len(payload.get("tools", [])), 1)
        tool_names = {item["name"] for item in payload.get("tools", [])}
        self.assertIn("knowledge_query_unit_profile", tool_names)
        self.assertIn("knowledge_query_unit_core_fields", tool_names)

    def test_skill_registry_dual_file_load(self) -> None:
        names = self.skill_registry.list_names()
        self.assertEqual(names, ["build", "scout", "train", "verify"])
        for name in names:
            spec = self.skill_registry.get(name)
            self.assertGreater(len(spec.allowlist), 0)
            self.assertEqual(spec.flow.skill_name, spec.tool_list.skill_name)

    def test_runtime_resolves_skill_by_task_type(self) -> None:
        request = SubAgentTaskRequest(
            task_id="task_build_01",
            task_type="construct_structure",
            goal="build barracks",
            instance_id="game_001",
            max_reasoning_rounds=2,
            max_tool_calls=2,
        )
        result = self.runtime.run_task(request)
        self.assertEqual(result.skill_name, "build")
        self.assertEqual(result.final_status, "completed")
        self.assertGreater(result.tool_calls_used, 0)

    def test_runtime_enforces_static_allowlist_by_filtering_candidates(self) -> None:
        request = SubAgentTaskRequest(
            task_id="task_build_blocked",
            task_type="construct_structure",
            goal="must not call combat tool",
            instance_id="game_001",
            candidate_tools=("unit_cmd_attack",),
            max_reasoning_rounds=2,
            max_tool_calls=2,
        )
        result = self.runtime.run_task(request)
        self.assertEqual(result.skill_name, "build")
        self.assertEqual(result.final_status, "failed")
        self.assertEqual(result.termination_reason, "no_allowed_tools_for_task")
        self.assertEqual(result.tool_calls_used, 0)

    def test_validation_flags_can_mark_result_for_review(self) -> None:
        request = SubAgentTaskRequest(
            task_id="task_build_validation",
            task_type="construct_structure",
            goal="build factory",
            instance_id="game_001",
            max_reasoning_rounds=2,
            max_tool_calls=2,
            validation_flags={"resource_is_sufficient": False},
        )
        result = self.runtime.run_task(request)
        self.assertEqual(result.skill_name, "build")
        self.assertEqual(result.final_status, "needs_review")

    def test_runtime_can_use_llm_planned_tool_order(self) -> None:
        runtime_with_llm = SubAgentRuntime(
            tool_registry=self.tool_registry,
            skill_registry=self.skill_registry,
            tool_executor=self.tool_executor,
            llm_service=_FakeLLMService(),
        )
        request = SubAgentTaskRequest(
            task_id="task_build_llm_plan",
            task_type="construct_structure",
            goal="prepare build proposal quickly",
            instance_id="game_001",
            candidate_tools=("botai_find_placement", "botai_can_afford"),
            max_reasoning_rounds=1,
            max_tool_calls=1,
        )
        result = runtime_with_llm.run_task(request)
        self.assertEqual(result.final_status, "completed")
        self.assertEqual(result.tool_calls_used, 1)
        self.assertEqual(len(result.react_trace), 1)
        self.assertEqual(result.react_trace[0].tool_name, "botai_can_afford")
        self.assertIn("plan_source=fake_llm", result.react_trace[0].reason)

    def test_runtime_can_batch_parallel_read_tools_in_one_round(self) -> None:
        request = SubAgentTaskRequest(
            task_id="task_build_parallel_reads",
            task_type="construct_structure",
            goal="query resource and placement in parallel",
            instance_id="game_001",
            candidate_tools=("botai_can_afford", "botai_find_placement"),
            max_reasoning_rounds=3,
            max_tool_calls=2,
            max_parallel_tool_calls=2,
        )
        result = self.runtime.run_task(request)
        self.assertEqual(result.final_status, "completed")
        self.assertEqual(result.tool_calls_used, 2)
        self.assertEqual(result.rounds_used, 1)
        self.assertEqual(len(result.react_trace), 2)
        self.assertTrue(all(item.round_index == 1 for item in result.react_trace))
        self.assertEqual(len(result.batch_trace), 1)
        self.assertTrue(all(item.batch_id for item in result.react_trace))
        self.assertEqual(result.batch_trace[0].batch_group, "query")
        self.assertEqual(result.batch_trace[0].status, "completed")

    def test_runtime_emits_failure_receipt_and_batch_status(self) -> None:
        fail_executor = ToolExecutor(self.tool_registry)
        for tool_name in self.tool_registry.list_names():
            fail_executor.register_handler(tool_name, self._mock_handler(tool_name))

        def _fail_handler(instance_id: str | None, inputs: dict):
            raise RuntimeError("forced_runtime_failure")

        fail_executor.register_handler("botai_can_afford", _fail_handler)
        runtime = SubAgentRuntime(
            tool_registry=self.tool_registry,
            skill_registry=self.skill_registry,
            tool_executor=fail_executor,
        )
        request = SubAgentTaskRequest(
            task_id="task_build_failure_receipt",
            task_type="construct_structure",
            goal="simulate one failed query tool",
            instance_id="game_001",
            candidate_tools=("botai_can_afford",),
            max_reasoning_rounds=1,
            max_tool_calls=1,
        )
        result = runtime.run_task(request)
        self.assertEqual(result.final_status, "failed")
        self.assertEqual(len(result.batch_trace), 1)
        self.assertEqual(result.batch_trace[0].status, "failed")
        self.assertEqual(len(result.failure_receipts), 1)
        self.assertEqual(result.failure_receipts[0].batch_id, result.batch_trace[0].batch_id)


if __name__ == "__main__":
    unittest.main()
