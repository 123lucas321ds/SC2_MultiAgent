from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from app.runner import run
from runtime.game_instance import GameInstance
from state.task_board import Task, TaskStatus


class TestPhase2RuntimeWiring(unittest.TestCase):
    def test_game_instance_wires_main_agent_and_state_hub(self) -> None:
        instance = GameInstance(instance_id="game_001")
        instance.boot()
        instance.register_tasks(
            [
                Task(
                    task_id="task_build_1",
                    instance_id="game_001",
                    goal="build barracks",
                    task_type="construct_structure",
                    priority=90,
                    constraints={
                        "slot_locks": ["slot_conflict"],
                        "resource_cost": {"minerals": 150, "vespene": 0},
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                ),
                Task(
                    task_id="task_build_2",
                    instance_id="game_001",
                    goal="build factory",
                    task_type="construct_structure",
                    priority=40,
                    constraints={
                        "slot_locks": ["slot_conflict"],
                        "resource_cost": {"minerals": 150, "vespene": 100},
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                ),
            ]
        )
        cycle_result = instance.run_cycle(
            resource_budget={"minerals": 500, "vespene": 300},
            current_cycle=7,
        )

        self.assertEqual(len(cycle_result.proposals), 2)
        self.assertEqual(cycle_result.rework_task_ids, ("task_build_2",))
        self.assertEqual(
            instance.state.task_board.get_task("task_build_1").status,
            TaskStatus.APPROVED,
        )
        self.assertEqual(
            instance.state.task_board.get_task("task_build_2").status,
            TaskStatus.REWORK_REQUIRED,
        )
        latest = instance.state.latest_snapshot()
        self.assertIsNotNone(latest)
        assert latest is not None
        self.assertEqual(latest.cycle, 7)
        event_types = [event.event_type for event in instance.drain_events()]
        self.assertIn("instance.booted", event_types)
        self.assertIn("cycle.completed", event_types)

    def test_runner_loads_json_config_and_executes_cycle(self) -> None:
        with TemporaryDirectory() as temp_dir:
            config_path = Path(temp_dir) / "system.json"
            config_payload = {
                "system_name": "SC2_02",
                "stage": "phase3_p2_test",
                "cycle": {"current_cycle": 12},
                "default_resource_budget": {"minerals": 600, "vespene": 200},
                "instances": [
                    {
                        "instance_id": "runner_instance",
                        "tasks": [
                            {
                                "task_id": "task_runner_build",
                                "goal": "build barracks",
                                "task_type": "construct_structure",
                                "priority": 80,
                                "constraints": {
                                    "fallback_tool_name": "botai_build",
                                    "max_reasoning_rounds": 1,
                                    "max_tool_calls": 1,
                                },
                            }
                        ],
                    }
                ],
            }
            config_path.write_text(
                json.dumps(config_payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )

            results = run(config_path=config_path)
            self.assertIn("runner_instance", results)
            result = results["runner_instance"]
            self.assertEqual(len(result.proposals), 1)
            self.assertEqual(result.proposals[0].task_id, "task_runner_build")


if __name__ == "__main__":
    unittest.main()

