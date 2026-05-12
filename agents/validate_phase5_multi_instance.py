from __future__ import annotations

from pathlib import Path
import sys

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from app.supervisor import SystemSupervisor
    from state.task_board import Task, TaskStatus
else:
    from app.supervisor import SystemSupervisor
    from state.task_board import Task, TaskStatus


def main() -> int:
    supervisor = SystemSupervisor.from_config(
        {
            "instances": [
                {"instance_id": "multi_a"},
                {"instance_id": "multi_b"},
            ]
        }
    )
    supervisor.boot_all()

    # Inject an instance-local failure handler to verify cross-instance isolation.
    def _fail_build(instance_id: str | None, inputs: dict):
        raise RuntimeError("forced failure for instance multi_b")

    supervisor.instances["multi_b"].register_tool_handler("botai_build", _fail_build)
    supervisor.register_tasks(
        {
            "multi_a": [
                Task(
                    task_id="task_multi_a",
                    instance_id="multi_a",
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
            "multi_b": [
                Task(
                    task_id="task_multi_b",
                    instance_id="multi_b",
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
            "multi_a": {"minerals": 500, "vespene": 0},
            "multi_b": {"minerals": 500, "vespene": 0},
        },
        current_cycle=120,
        verification_window_cycles=3,
    )
    result_a = results["multi_a"]
    result_b = results["multi_b"]

    if result_a.verification_result.status != "accepted_by_game":
        raise RuntimeError(f"unexpected status for multi_a: {result_a.verification_result.status}")
    if result_b.verification_result.status != "failed":
        raise RuntimeError(f"unexpected status for multi_b: {result_b.verification_result.status}")
    if not result_b.replan_result.should_replan:
        raise RuntimeError("multi_b should trigger replan after forced failure")

    task_a = supervisor.instances["multi_a"].state.task_board.get_task("task_multi_a")
    task_b = supervisor.instances["multi_b"].state.task_board.get_task("task_multi_b")
    if task_a.status != TaskStatus.DONE:
        raise RuntimeError(f"unexpected task status for multi_a: {task_a.status.value}")
    if task_b.status != TaskStatus.REWORK_REQUIRED:
        raise RuntimeError(f"unexpected task status for multi_b: {task_b.status.value}")

    print("phase5_multi_instance_validation:")
    print(
        "  - multi_a: "
        f"status={result_a.verification_result.status}, "
        f"replan={result_a.replan_result.should_replan}"
    )
    print(
        "  - multi_b: "
        f"status={result_b.verification_result.status}, "
        f"replan={result_b.replan_result.should_replan}, "
        f"targets={list(result_b.replan_result.target_task_ids)}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

