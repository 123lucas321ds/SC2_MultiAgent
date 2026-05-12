from __future__ import annotations

from pathlib import Path
import sys

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from infra.metrics import MetricsConfig, MetricsService
    from runtime.game_instance import GameInstance
    from state.task_board import Task
else:
    from infra.metrics import MetricsConfig, MetricsService
    from runtime.game_instance import GameInstance
    from state.task_board import Task


def _build_memory_metrics_service() -> MetricsService:
    config = MetricsConfig.from_dict(
        {
            "enabled": True,
            "service": "SC2_02",
            "flush_interval_sec": 5,
            "default_tags": {"stage": "phase8-validator"},
            "high_cardinality_tag_keys": ["task_id", "proposal_id", "trace_id"],
            "sampling": {"default_rate": 1.0},
            "sinks": [{"type": "memory", "enabled": True}],
        }
    )
    return MetricsService(config=config)


def main() -> int:
    metrics = _build_memory_metrics_service()
    instance = GameInstance(instance_id="phase8_obs", metrics_service=metrics)
    instance.boot()

    def _fail_read(instance_id: str | None, inputs: dict):
        raise RuntimeError("forced read failure for phase8 observability validator")

    instance.register_tool_handler("botai_can_afford", _fail_read)
    instance.register_tasks(
        [
            Task(
                task_id="task_phase8_ok",
                instance_id="phase8_obs",
                goal="collect query observations",
                task_type="construct_structure",
                priority=90,
                constraints={
                    "candidate_tools": ["botai_find_placement", "botai_can_afford"],
                    "fallback_tool_name": "botai_build",
                    "max_reasoning_rounds": 2,
                    "max_tool_calls": 2,
                    "max_parallel_tool_calls": 2,
                },
            )
        ]
    )
    result = instance.run_phase4_cycle(
        resource_budget={"minerals": 500, "vespene": 0},
        current_cycle=180,
        verification_window_cycles=3,
    )
    summary = metrics.summary()

    required_counters = [
        "tool.call.total",
        "tool.batch.total",
        "react.batch.total",
        "react.run.total",
    ]
    for key in required_counters:
        if key not in summary["counters"] or summary["counters"][key] < 1:
            raise RuntimeError(f"missing or invalid counter metric: {key}")

    required_histograms = [
        "tool.call.duration_ms",
        "tool.batch.duration_ms",
        "react.batch.duration_ms",
        "react.run.duration_ms",
    ]
    for key in required_histograms:
        hist = summary["histograms"].get(key)
        if not hist or hist["count"] < 1:
            raise RuntimeError(f"missing or invalid histogram metric: {key}")

    required_events = [
        "tool.batch.completed",
        "react.batch.completed",
        "react.run.completed",
    ]
    for key in required_events:
        if summary["events"].get(key, 0) < 1:
            raise RuntimeError(f"missing event metric: {key}")

    if summary["events"].get("tool.call.failed", 0) < 1:
        raise RuntimeError("tool.call.failed should be emitted in phase8 validator")

    print("phase8_observability_validation:")
    print(
        "  - verification_status="
        f"{result.verification_result.status}, "
        f"should_replan={result.replan_result.should_replan}"
    )
    print(
        "  - tool_call_p95_ms="
        f"{summary['histograms']['tool.call.duration_ms']['p95']:.3f}, "
        f"react_run_p95_ms={summary['histograms']['react.run.duration_ms']['p95']:.3f}"
    )
    print(
        "  - counters: "
        f"tool.call.total={summary['counters']['tool.call.total']}, "
        f"react.run.total={summary['counters']['react.run.total']}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
