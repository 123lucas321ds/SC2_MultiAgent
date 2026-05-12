from __future__ import annotations

from pathlib import Path
import sys

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from agents.message_schema import SubAgentTaskRequest
    from agents.subagent_runtime import SubAgentRuntime
    from skills.registry import SkillRegistry
    from tools.executor import ToolExecutor
    from tools.registry import ToolRegistry
else:
    from .message_schema import SubAgentTaskRequest
    from .subagent_runtime import SubAgentRuntime
    from skills.registry import SkillRegistry
    from tools.executor import ToolExecutor
    from tools.registry import ToolRegistry


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    tool_registry = ToolRegistry()
    tool_registry.load_manifests_dir(root / "tools" / "manifests")
    tool_executor = ToolExecutor(tool_registry)

    for tool_name in tool_registry.list_names():
        tool_executor.register_handler(tool_name, _mock_handler(tool_name))

    skill_registry = SkillRegistry(tool_registry=tool_registry)
    skill_registry.load_from_dirs(
        root / "skills" / "definitions" / "flows",
        root / "skills" / "definitions" / "tool_lists",
    )

    runtime = SubAgentRuntime(
        tool_registry=tool_registry,
        skill_registry=skill_registry,
        tool_executor=tool_executor,
    )

    requests = [
        SubAgentTaskRequest(
            task_id="task_build_01",
            task_type="construct_structure",
            goal="build barracks",
            instance_id="game_001",
            max_reasoning_rounds=3,
            max_tool_calls=3,
        ),
        SubAgentTaskRequest(
            task_id="task_train_01",
            task_type="train_unit",
            goal="train marines",
            instance_id="game_001",
            max_reasoning_rounds=3,
            max_tool_calls=3,
        ),
        SubAgentTaskRequest(
            task_id="task_scout_01",
            task_type="scout_enemy",
            goal="scout enemy start",
            instance_id="game_001",
            max_reasoning_rounds=2,
            max_tool_calls=2,
        ),
        SubAgentTaskRequest(
            task_id="task_verify_01",
            task_type="verify_execution",
            goal="verify issued orders",
            instance_id="game_001",
            max_reasoning_rounds=2,
            max_tool_calls=2,
        ),
        SubAgentTaskRequest(
            task_id="task_build_blocked",
            task_type="construct_structure",
            goal="ensure allowlist blocks non-skill tool candidates",
            instance_id="game_001",
            candidate_tools=("unit_cmd_attack",),
            max_reasoning_rounds=2,
            max_tool_calls=2,
        ),
    ]

    print("phase2_runtime_results:")
    for req in requests:
        result = runtime.run_task(req)
        print(
            f"  - {req.task_id}: skill={result.skill_name}, status={result.final_status}, "
            f"rounds={result.rounds_used}, tools={result.tool_calls_used}, "
            f"termination={result.termination_reason}"
        )
    return 0


def _mock_handler(tool_name: str):
    def _handler(instance_id: str | None, inputs: dict):
        return {
            "ok": True,
            "tool_name": tool_name,
            "instance_id": instance_id,
            "react_round": inputs.get("react_round"),
        }

    return _handler


if __name__ == "__main__":
    raise SystemExit(main())
