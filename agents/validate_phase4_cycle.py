from __future__ import annotations

from pathlib import Path
import sys

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from runtime.game_instance import GameInstance
    from state.task_board import Task
else:
    from runtime.game_instance import GameInstance
    from state.task_board import Task


def main() -> int:
    success = _run_success_case()
    failure = _run_failure_case()

    print("phase4_cycle_validation:")
    print(
        f"  - success_case: status={success.verification_result.status}, "
        f"wakeup={success.wakeup_result.suggested_wakeup_cycle}, "
        f"replan={success.replan_result.should_replan}"
    )
    print(
        f"  - failure_case: status={failure.verification_result.status}, "
        f"wakeup={failure.wakeup_result.suggested_wakeup_cycle}, "
        f"replan={failure.replan_result.should_replan}, "
        f"targets={list(failure.replan_result.target_task_ids)}"
    )
    return 0


def _run_success_case():
    instance = GameInstance(instance_id="phase4_success")
    instance.boot()
    instance.register_tasks(
        [
            Task(
                task_id="task_phase4_success",
                instance_id="phase4_success",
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
        current_cycle=50,
        verification_window_cycles=3,
    )
    if result.verification_result.status != "accepted_by_game":
        raise RuntimeError(f"unexpected success status: {result.verification_result.status}")
    if result.replan_result.should_replan:
        raise RuntimeError("success case should not require replan")
    return result


def _run_failure_case():
    instance = GameInstance(instance_id="phase4_failure")
    instance.boot()

    def _fail_build(instance_id: str | None, inputs: dict):
        raise RuntimeError("forced execution failure for phase4 validation")

    instance.register_tool_handler("botai_build", _fail_build)
    instance.register_tasks(
        [
            Task(
                task_id="task_phase4_failure",
                instance_id="phase4_failure",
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
        current_cycle=60,
        verification_window_cycles=3,
    )
    if result.verification_result.status != "failed":
        raise RuntimeError(f"unexpected failure status: {result.verification_result.status}")
    if not result.replan_result.should_replan:
        raise RuntimeError("failure case should require replan")
    return result


if __name__ == "__main__":
    raise SystemExit(main())

