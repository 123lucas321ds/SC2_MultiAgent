from __future__ import annotations

import unittest

from runtime.game_instance import GameInstance
from runtime.wakeup_scheduler import WakeupEvent
from state.task_board import Task, TaskStatus


class _FakeBotAI:
    def __init__(self) -> None:
        self.time = 0.0
        self.minerals = 50
        self.vespene = 0
        self.supply_used = 12
        self.supply_cap = 15
        self.workers = [object() for _ in range(12)]
        self.structures = [object()]
        self.units = [object() for _ in range(12)]
        self.townhalls = [object()]
        self.idle_worker_count = 1


class TestPhase4Cycle(unittest.TestCase):
    def test_phase4_success_path(self) -> None:
        instance = GameInstance(instance_id="phase4_unit_success")
        instance.boot()
        instance.register_tasks(
            [
                Task(
                    task_id="task_success",
                    instance_id="phase4_unit_success",
                    goal="build barracks",
                    task_type="construct_structure",
                    priority=90,
                    constraints={
                        "candidate_tools": ["unit_cmd_attack"],
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                )
            ]
        )

        result = instance.run_phase4_cycle(
            resource_budget={"minerals": 500, "vespene": 0},
            current_cycle=10,
            verification_window_cycles=4,
        )
        self.assertGreaterEqual(result.execution_result.accepted_commands, 1)
        self.assertEqual(result.verification_result.status, "accepted_by_game")
        self.assertEqual(instance.state.task_board.get_task("task_success").status, TaskStatus.DONE)
        self.assertFalse(result.replan_result.should_replan)
        self.assertGreater(result.wakeup_result.suggested_wakeup_cycle, 10)

    def test_phase4_failure_triggers_replan(self) -> None:
        instance = GameInstance(instance_id="phase4_unit_failure")
        instance.boot()

        def _fail_build(instance_id: str | None, inputs: dict):
            raise RuntimeError("forced failure in unit test")

        instance.register_tool_handler("botai_build", _fail_build)
        instance.register_tasks(
            [
                Task(
                    task_id="task_failure",
                    instance_id="phase4_unit_failure",
                    goal="build factory",
                    task_type="construct_structure",
                    priority=90,
                    constraints={
                        "candidate_tools": ["unit_cmd_attack"],
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                )
            ]
        )

        result = instance.run_phase4_cycle(
            resource_budget={"minerals": 500, "vespene": 0},
            current_cycle=20,
            verification_window_cycles=3,
        )
        self.assertGreaterEqual(result.execution_result.rejected_commands, 1)
        self.assertEqual(result.verification_result.status, "failed")
        self.assertEqual(instance.state.task_board.get_task("task_failure").status, TaskStatus.REWORK_REQUIRED)
        self.assertTrue(result.replan_result.should_replan)
        self.assertEqual(result.replan_result.target_task_ids, ("task_failure",))

    def test_phase4_records_main_agent_decision_history(self) -> None:
        instance = GameInstance(instance_id="phase4_context_history")
        instance.boot()
        instance.register_tasks(
            [
                Task(
                    task_id="task_context_history",
                    instance_id="phase4_context_history",
                    goal="build supply depot",
                    task_type="construct_structure",
                    priority=80,
                    constraints={
                        "candidate_tools": ["unit_cmd_attack"],
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                )
            ]
        )
        result = instance.run_phase4_cycle(
            resource_budget={"minerals": 500, "vespene": 0},
            current_cycle=1,
            verification_window_cycles=2,
        )
        history = instance.list_main_agent_decision_history(limit=5)
        self.assertEqual(len(history), 1)
        record = history[0]
        self.assertEqual(record.cycle, 1)
        self.assertIn("task_context_history", record.phase3_summary.get("approved_task_ids", []))
        self.assertGreaterEqual(len(record.spawned_subagents), 1)
        self.assertGreaterEqual(len(record.subagent_return_summaries), 1)
        self.assertEqual(
            record.execution_summary.get("accepted_commands"),
            result.execution_result.accepted_commands,
        )
        runtime_context = instance.get_main_agent_runtime_context()
        self.assertIn("decision_history", runtime_context)
        self.assertEqual(runtime_context.get("cycle"), 1)

    def test_phase4_second_cycle_has_previous_context_and_environment_delta(self) -> None:
        instance = GameInstance(instance_id="phase4_context_delta")
        bot = _FakeBotAI()
        instance.boot()
        instance.bind_bot_ai(bot)
        instance.register_tasks(
            [
                Task(
                    task_id="task_context_delta",
                    instance_id="phase4_context_delta",
                    goal="build barracks",
                    task_type="construct_structure",
                    priority=80,
                    constraints={
                        "candidate_tools": ["unit_cmd_attack"],
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                )
            ]
        )
        instance.run_phase4_cycle(
            resource_budget={"minerals": 500, "vespene": 0},
            current_cycle=1,
            verification_window_cycles=2,
        )

        bot.time = 21.5
        bot.minerals = 140
        bot.supply_used = 14
        bot.workers = [object() for _ in range(13)]
        instance.wakeup_scheduler.add(
            WakeupEvent(
                instance_id="phase4_context_delta",
                wakeup_cycle=2,
                reason="manual_recheck",
            )
        )
        instance.run_phase4_cycle(
            resource_budget={"minerals": 600, "vespene": 0},
            current_cycle=2,
            verification_window_cycles=2,
        )
        history = instance.list_main_agent_decision_history(limit=10)
        self.assertEqual(len(history), 2)
        first, second = history[0], history[1]
        self.assertEqual(second.previous_wakeup_cycle, first.cycle)
        self.assertEqual(second.previous_wakeup_reason, first.wake_reason)
        self.assertEqual(second.wake_reason, "scheduler")
        self.assertEqual(second.environment_delta.get("minerals"), 90)
        self.assertEqual(second.environment_delta.get("worker_count"), 1)
        self.assertEqual(second.game_time_seconds, 21.5)
        instance.unbind_bot_ai()


if __name__ == "__main__":
    unittest.main()
