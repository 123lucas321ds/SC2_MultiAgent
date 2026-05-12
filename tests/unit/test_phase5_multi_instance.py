from __future__ import annotations

import unittest

from app.supervisor import SystemSupervisor
from state.task_board import Task, TaskStatus


class TestPhase5MultiInstance(unittest.TestCase):
    def test_shared_registry_and_instance_local_executor(self) -> None:
        supervisor = SystemSupervisor.from_config(
            {"instances": [{"instance_id": "a"}, {"instance_id": "b"}]}
        )
        self.assertIsNotNone(supervisor.shared_tool_registry)
        self.assertIsNotNone(supervisor.shared_skill_registry)

        instance_a = supervisor.instances["a"]
        instance_b = supervisor.instances["b"]
        self.assertIs(instance_a.tool_registry, instance_b.tool_registry)
        self.assertIs(instance_a.skill_registry, instance_b.skill_registry)
        self.assertIsNot(instance_a.tool_executor, instance_b.tool_executor)
        self.assertIsNot(instance_a.state, instance_b.state)

    def test_multi_instance_phase4_isolation(self) -> None:
        supervisor = SystemSupervisor.from_config(
            {"instances": [{"instance_id": "a"}, {"instance_id": "b"}]}
        )
        supervisor.boot_all()

        def _fail_build(instance_id: str | None, inputs: dict):
            raise RuntimeError("forced failure in instance b")

        supervisor.instances["b"].register_tool_handler("botai_build", _fail_build)
        supervisor.register_tasks(
            {
                "a": [
                    Task(
                        task_id="task_a",
                        instance_id="a",
                        goal="build barracks",
                        task_type="construct_structure",
                        constraints={
                            "candidate_tools": ["unit_cmd_attack"],
                            "fallback_tool_name": "botai_build",
                            "max_reasoning_rounds": 1,
                            "max_tool_calls": 1,
                        },
                    )
                ],
                "b": [
                    Task(
                        task_id="task_b",
                        instance_id="b",
                        goal="build factory",
                        task_type="construct_structure",
                        constraints={
                            "candidate_tools": ["unit_cmd_attack"],
                            "fallback_tool_name": "botai_build",
                            "max_reasoning_rounds": 1,
                            "max_tool_calls": 1,
                        },
                    )
                ],
            }
        )
        results = supervisor.run_phase4_once(
            resource_budgets={
                "a": {"minerals": 500, "vespene": 0},
                "b": {"minerals": 500, "vespene": 0},
            },
            current_cycle=200,
            verification_window_cycles=3,
        )
        self.assertEqual(results["a"].verification_result.status, "accepted_by_game")
        self.assertEqual(results["b"].verification_result.status, "failed")
        self.assertFalse(results["a"].replan_result.should_replan)
        self.assertTrue(results["b"].replan_result.should_replan)

        self.assertEqual(
            supervisor.instances["a"].state.task_board.get_task("task_a").status,
            TaskStatus.DONE,
        )
        self.assertEqual(
            supervisor.instances["b"].state.task_board.get_task("task_b").status,
            TaskStatus.REWORK_REQUIRED,
        )

        wakeups_a = supervisor.instances["a"].pop_due_wakeup_events(current_cycle=999)
        wakeups_b = supervisor.instances["b"].pop_due_wakeup_events(current_cycle=999)
        self.assertEqual(len(wakeups_a), 1)
        self.assertEqual(len(wakeups_b), 1)
        self.assertEqual(wakeups_a[0].instance_id, "a")
        self.assertEqual(wakeups_b[0].instance_id, "b")


if __name__ == "__main__":
    unittest.main()

