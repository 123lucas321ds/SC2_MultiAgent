from __future__ import annotations

from pathlib import Path
import sys

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from agents.main_agent import MainAgent
    from agents.subagent_runtime import SubAgentRuntime
    from flows.arbitration_flow import ArbitrationFlow
    from flows.proposal_flow import ProposalFlow
    from skills.registry import SkillRegistry
    from state.reservation_store import ReservationStore
    from state.task_board import Task, TaskBoard
    from tools.executor import ToolExecutor
    from tools.registry import ToolRegistry
else:
    from .main_agent import MainAgent
    from .subagent_runtime import SubAgentRuntime
    from flows.arbitration_flow import ArbitrationFlow
    from flows.proposal_flow import ProposalFlow
    from skills.registry import SkillRegistry
    from state.reservation_store import ReservationStore
    from state.task_board import Task, TaskBoard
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
    subagent_runtime = SubAgentRuntime(
        tool_registry=tool_registry,
        skill_registry=skill_registry,
        tool_executor=tool_executor,
    )

    reservation_store = ReservationStore()
    main_agent = MainAgent(
        instance_id="game_001",
        subagent_runtime=subagent_runtime,
        task_board=TaskBoard(),
        proposal_flow=ProposalFlow(),
        arbitration_flow=ArbitrationFlow(),
        reservation_store=reservation_store,
        proposal_parallelism=2,
    )

    tasks = [
        Task(
            task_id="task_build_barracks",
            instance_id="game_001",
            goal="build barracks",
            task_type="construct_structure",
            priority=90,
            constraints={
                "slot_locks": ["slot::barracks::1"],
                "resource_cost": {"minerals": 150, "vespene": 0},
                "fallback_tool_name": "botai_build",
            },
        ),
        Task(
            task_id="task_build_factory",
            instance_id="game_001",
            goal="build factory",
            task_type="construct_structure",
            priority=50,
            constraints={
                "slot_locks": ["slot::barracks::1"],
                "resource_cost": {"minerals": 150, "vespene": 100},
                "fallback_tool_name": "botai_build",
            },
        ),
    ]
    main_agent.register_tasks(tasks)
    cycle = main_agent.run_phase3_cycle(resource_budget={"minerals": 400, "vespene": 200}, current_cycle=100)

    print("phase3_cycle_result:")
    print(f"  proposals={len(cycle.proposals)}")
    print(f"  approved_tasks={list(cycle.approved_task_ids)}")
    print(f"  rework_tasks={list(cycle.rework_task_ids)}")
    print(f"  final_plan={list(cycle.arbitration_decision.final_plan)}")
    print(f"  conflicts={len(cycle.arbitration_decision.conflicts)}")
    for item in cycle.arbitration_decision.conflicts:
        print(f"    - {item.conflict_type.value}: {item.message}")
    return 0


def _mock_handler(tool_name: str):
    def _handler(instance_id: str | None, inputs: dict):
        return {
            "ok": True,
            "tool_name": tool_name,
            "instance_id": instance_id,
            "task_id": inputs.get("task_id"),
        }

    return _handler


if __name__ == "__main__":
    raise SystemExit(main())
