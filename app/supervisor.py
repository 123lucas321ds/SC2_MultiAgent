from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any

from agents.main_agent import Phase3CycleResult
from runtime.game_instance import GameInstance, Phase4CycleResult, RuntimePaths
from skills.registry import SkillRegistry
from state.task_board import Task
from tools.registry import ToolRegistry


@dataclass
class SystemSupervisor:
    """Config-driven multi-instance supervisor with minimal P2 runtime wiring."""

    instances: dict[str, GameInstance] = field(default_factory=dict)
    shared_tool_registry: ToolRegistry | None = None
    shared_skill_registry: SkillRegistry | None = None

    @classmethod
    def from_config(cls, config: Mapping[str, Any]) -> "SystemSupervisor":
        runtime_paths = RuntimePaths.default()
        shared_tool_registry = ToolRegistry()
        shared_tool_registry.load_manifests_dir(runtime_paths.tool_manifest_dir)
        shared_skill_registry = SkillRegistry(tool_registry=shared_tool_registry)
        shared_skill_registry.load_from_dirs(
            runtime_paths.skill_flow_dir,
            runtime_paths.skill_tool_list_dir,
        )
        supervisor = cls(
            shared_tool_registry=shared_tool_registry,
            shared_skill_registry=shared_skill_registry,
        )
        raw_instances = config.get("instances", [])
        if not isinstance(raw_instances, list) or not raw_instances:
            raw_instances = [{"instance_id": "default_instance"}]

        for item in raw_instances:
            if not isinstance(item, Mapping):
                continue
            instance_id = str(item.get("instance_id", "")).strip()
            if not instance_id:
                continue
            supervisor.add_instance(
                GameInstance(
                    instance_id=instance_id,
                    runtime_paths=runtime_paths,
                    shared_tool_registry=shared_tool_registry,
                    shared_skill_registry=shared_skill_registry,
                )
            )

        if not supervisor.instances:
            supervisor.add_instance(
                GameInstance(
                    instance_id="default_instance",
                    runtime_paths=runtime_paths,
                    shared_tool_registry=shared_tool_registry,
                    shared_skill_registry=shared_skill_registry,
                )
            )
        return supervisor

    def add_instance(self, instance: GameInstance) -> None:
        self.instances[instance.instance_id] = instance

    def boot_all(self) -> None:
        for instance in self.instances.values():
            instance.boot()

    def register_tasks(self, tasks_by_instance: Mapping[str, list[Task]]) -> None:
        for instance_id, tasks in tasks_by_instance.items():
            instance = self.instances.get(instance_id)
            if instance is None:
                continue
            if tasks:
                instance.register_tasks(tasks)

    async def run_once_async(
        self,
        resource_budgets: Mapping[str, Mapping[str, int]] | None = None,
        current_cycle: int | None = None,
    ) -> dict[str, Phase3CycleResult]:
        budgets = resource_budgets or {}
        outputs: dict[str, Phase3CycleResult] = {}
        for instance_id, instance in sorted(self.instances.items()):
            budget = budgets.get(instance_id, {"minerals": 0, "vespene": 0})
            outputs[instance_id] = await instance.run_cycle_async(
                resource_budget=budget,
                current_cycle=current_cycle,
            )
        return outputs

    def run_once(
        self,
        resource_budgets: Mapping[str, Mapping[str, int]] | None = None,
        current_cycle: int | None = None,
    ) -> dict[str, Phase3CycleResult]:
        return _run_sync(
            self.run_once_async(
                resource_budgets=resource_budgets,
                current_cycle=current_cycle,
            )
        )

    async def run_phase4_once_async(
        self,
        resource_budgets: Mapping[str, Mapping[str, int]] | None = None,
        current_cycle: int | None = None,
        verification_window_cycles: int = 5,
    ) -> dict[str, Phase4CycleResult]:
        budgets = resource_budgets or {}
        outputs: dict[str, Phase4CycleResult] = {}
        for instance_id, instance in sorted(self.instances.items()):
            budget = budgets.get(instance_id, {"minerals": 0, "vespene": 0})
            outputs[instance_id] = await instance.run_phase4_cycle_async(
                resource_budget=budget,
                current_cycle=current_cycle,
                verification_window_cycles=verification_window_cycles,
            )
        return outputs

    def run_phase4_once(
        self,
        resource_budgets: Mapping[str, Mapping[str, int]] | None = None,
        current_cycle: int | None = None,
        verification_window_cycles: int = 5,
    ) -> dict[str, Phase4CycleResult]:
        return _run_sync(
            self.run_phase4_once_async(
                resource_budgets=resource_budgets,
                current_cycle=current_cycle,
                verification_window_cycles=verification_window_cycles,
            )
        )


def _run_sync(awaitable):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "SystemSupervisor sync API cannot run inside an active event loop; "
        "use run_once_async / run_phase4_once_async instead."
    )
