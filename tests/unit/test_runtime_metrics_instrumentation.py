from __future__ import annotations

import unittest

from infra.metrics import MetricsConfig, MetricsService
from runtime.game_instance import GameInstance
from state.task_board import Task


def _build_memory_metrics_service() -> MetricsService:
    config = MetricsConfig.from_dict(
        {
            "enabled": True,
            "service": "SC2_02",
            "flush_interval_sec": 5,
            "default_tags": {"stage": "unit-test"},
            "high_cardinality_tag_keys": ["task_id", "proposal_id", "trace_id"],
            "sampling": {"default_rate": 1.0},
            "sinks": [{"type": "memory", "enabled": True}],
        }
    )
    return MetricsService(config=config)


class TestRuntimeMetricsInstrumentation(unittest.TestCase):
    def test_phase3_cycle_emits_proposal_and_arbitration_metrics(self) -> None:
        metrics = _build_memory_metrics_service()
        instance = GameInstance(instance_id="metric_phase3", metrics_service=metrics)
        instance.boot()
        instance.register_tasks(
            [
                Task(
                    task_id="task_metric_build_1",
                    instance_id="metric_phase3",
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
                    task_id="task_metric_build_2",
                    instance_id="metric_phase3",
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

        result = instance.run_cycle(
            resource_budget={"minerals": 500, "vespene": 300},
            current_cycle=30,
        )
        self.assertEqual(len(result.proposals), 2)

        summary = metrics.summary()
        self.assertEqual(summary["counters"]["runtime.phase3.proposal.count"], 2.0)
        self.assertEqual(summary["counters"]["runtime.phase3.approved.count"], 1.0)
        self.assertEqual(summary["counters"]["runtime.phase3.rework.count"], 1.0)
        self.assertGreaterEqual(summary["counters"]["runtime.phase3.conflict.count"], 1.0)
        self.assertIn("runtime.cycle.duration_ms", summary["histograms"])
        self.assertIn("runtime.phase3.duration_ms", summary["histograms"])
        self.assertIn("tool.call.duration_ms", summary["histograms"])
        self.assertIn("tool.batch.duration_ms", summary["histograms"])
        self.assertIn("react.batch.duration_ms", summary["histograms"])
        self.assertIn("react.run.duration_ms", summary["histograms"])
        self.assertGreaterEqual(summary["counters"]["tool.call.total"], 1.0)
        self.assertGreaterEqual(summary["counters"]["react.batch.total"], 1.0)
        self.assertGreaterEqual(summary["counters"]["react.run.total"], 1.0)
        self.assertEqual(summary["events"]["runtime.phase3.arbitration.decision"], 1)
        self.assertEqual(summary["events"]["runtime.cycle.completed"], 1)
        self.assertGreaterEqual(summary["events"]["tool.batch.completed"], 1)
        self.assertGreaterEqual(summary["events"]["react.batch.completed"], 1)
        self.assertGreaterEqual(summary["events"]["react.run.completed"], 1)

    def test_phase4_success_emits_execution_and_verification_metrics(self) -> None:
        metrics = _build_memory_metrics_service()
        instance = GameInstance(instance_id="metric_phase4_ok", metrics_service=metrics)
        instance.boot()
        instance.register_tasks(
            [
                Task(
                    task_id="task_metric_success",
                    instance_id="metric_phase4_ok",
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
            current_cycle=40,
            verification_window_cycles=4,
        )
        self.assertEqual(result.verification_result.status, "accepted_by_game")

        summary = metrics.summary()
        self.assertGreaterEqual(summary["counters"]["runtime.phase4.execution.accepted_commands"], 1.0)
        self.assertEqual(summary["counters"]["runtime.phase4.execution.rejected_commands"], 0.0)
        self.assertEqual(summary["counters"]["runtime.phase4.verification.status.count"], 1.0)
        self.assertEqual(summary["counters"]["runtime.phase4.verification.accepted.count"], 1.0)
        self.assertEqual(summary["gauges"]["runtime.phase4.replan.flag"], 0.0)
        self.assertIn("runtime.phase4.execution.duration_ms", summary["histograms"])
        self.assertIn("runtime.phase4.verification.duration_ms", summary["histograms"])

    def test_phase4_failure_emits_failed_and_replan_metrics(self) -> None:
        metrics = _build_memory_metrics_service()
        instance = GameInstance(instance_id="metric_phase4_fail", metrics_service=metrics)
        instance.boot()

        def _fail_build(instance_id: str | None, inputs: dict):
            raise RuntimeError("forced failure for metrics unit test")

        instance.register_tool_handler("botai_build", _fail_build)
        instance.register_tasks(
            [
                Task(
                    task_id="task_metric_failure",
                    instance_id="metric_phase4_fail",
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
            current_cycle=50,
            verification_window_cycles=3,
        )
        self.assertEqual(result.verification_result.status, "failed")
        self.assertTrue(result.replan_result.should_replan)

        summary = metrics.summary()
        self.assertGreaterEqual(summary["counters"]["runtime.phase4.execution.rejected_commands"], 1.0)
        self.assertEqual(summary["counters"]["runtime.phase4.verification.failed.count"], 1.0)
        self.assertEqual(summary["gauges"]["runtime.phase4.replan.flag"], 1.0)
        self.assertGreaterEqual(summary["counters"]["runtime.phase4.replan.targets.count"], 1.0)
        self.assertGreaterEqual(summary["counters"]["tool.call.failure.count"], 1.0)
        self.assertGreaterEqual(summary["events"]["tool.call.failed"], 1)


if __name__ == "__main__":
    unittest.main()
