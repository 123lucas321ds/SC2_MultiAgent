from __future__ import annotations

import asyncio
import json
from pathlib import Path
import sys
from typing import Any

from collections.abc import Mapping

from agents.main_agent import Phase3CycleResult
from runtime.game_instance import Phase4CycleResult
from state.task_board import Task

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from app.supervisor import SystemSupervisor
else:
    from .supervisor import SystemSupervisor

DEFAULT_CONFIG = {
    "system_name": "SC2_02",
    "stage": "phase3",
    "runtime_mode": "phase3",
    "cycle": {"current_cycle": 1},
    "verification_window_cycles": 5,
    "default_resource_budget": {"minerals": 500, "vespene": 0},
    "instances": [{"instance_id": "default_instance", "tasks": []}],
}


async def run_async(
    config_path: str | Path | None = None,
    force_phase4: bool = False,
) -> dict[str, Phase3CycleResult] | dict[str, Phase4CycleResult]:
    config = load_system_config(config_path)
    supervisor = SystemSupervisor.from_config(config)
    supervisor.boot_all()
    supervisor.register_tasks(_build_tasks_by_instance(config))
    budget_map = _build_resource_budget_map(config)
    current_cycle = _read_current_cycle(config)
    runtime_mode = str(config.get("runtime_mode", "phase3")).strip().lower()
    use_phase4 = force_phase4 or runtime_mode in {"phase4", "phase5"}
    if use_phase4:
        results = await supervisor.run_phase4_once_async(
            resource_budgets=budget_map,
            current_cycle=current_cycle,
            verification_window_cycles=_read_verification_window(config),
        )
    else:
        results = await supervisor.run_once_async(
            resource_budgets=budget_map,
            current_cycle=current_cycle,
        )
    return results


def run(
    config_path: str | Path | None = None,
    force_phase4: bool = False,
) -> dict[str, Phase3CycleResult] | dict[str, Phase4CycleResult]:
    return _run_sync(run_async(config_path=config_path, force_phase4=force_phase4))


def load_system_config(config_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(config_path) if config_path is not None else _default_config_path()
    if not path.exists():
        return dict(DEFAULT_CONFIG)
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"system config must be a mapping: {path}")
    return payload


def _default_config_path() -> Path:
    return Path(__file__).resolve().parent.parent / "configs" / "system.json"


def _build_tasks_by_instance(config: Mapping[str, Any]) -> dict[str, list[Task]]:
    raw_instances = config.get("instances", [])
    if not isinstance(raw_instances, list):
        return {}

    tasks_by_instance: dict[str, list[Task]] = {}
    for raw_instance in raw_instances:
        if not isinstance(raw_instance, Mapping):
            continue
        instance_id = str(raw_instance.get("instance_id", "")).strip()
        if not instance_id:
            continue
        raw_tasks = raw_instance.get("tasks", [])
        if not isinstance(raw_tasks, list):
            continue
        tasks: list[Task] = []
        for raw_task in raw_tasks:
            task = _parse_task(raw_task, instance_id)
            if task is not None:
                tasks.append(task)
        tasks_by_instance[instance_id] = tasks
    return tasks_by_instance


def _build_resource_budget_map(config: Mapping[str, Any]) -> dict[str, dict[str, int]]:
    defaults = _normalize_budget(config.get("default_resource_budget"))
    raw_instances = config.get("instances", [])
    if not isinstance(raw_instances, list):
        return {"default_instance": defaults}

    budgets: dict[str, dict[str, int]] = {}
    for raw_instance in raw_instances:
        if not isinstance(raw_instance, Mapping):
            continue
        instance_id = str(raw_instance.get("instance_id", "")).strip()
        if not instance_id:
            continue
        budgets[instance_id] = _normalize_budget(raw_instance.get("resource_budget"), defaults)
    if not budgets:
        budgets["default_instance"] = defaults
    return budgets


def _read_current_cycle(config: Mapping[str, Any]) -> int:
    raw_cycle = config.get("cycle", {})
    if not isinstance(raw_cycle, Mapping):
        return 1
    return int(raw_cycle.get("current_cycle", 1))


def _read_verification_window(config: Mapping[str, Any]) -> int:
    return max(1, int(config.get("verification_window_cycles", 5)))


def _parse_task(raw_task: Any, instance_id: str) -> Task | None:
    if not isinstance(raw_task, Mapping):
        return None
    task_id = str(raw_task.get("task_id", "")).strip()
    goal = str(raw_task.get("goal", "")).strip()
    task_type = str(raw_task.get("task_type", "")).strip()
    if not task_id or not goal or not task_type:
        return None

    raw_constraints = raw_task.get("constraints", {})
    constraints = dict(raw_constraints) if isinstance(raw_constraints, Mapping) else {}
    raw_skill_name = raw_task.get("skill_name")
    skill_name = str(raw_skill_name).strip() if isinstance(raw_skill_name, str) else None
    return Task(
        task_id=task_id,
        instance_id=instance_id,
        goal=goal,
        task_type=task_type,
        priority=int(raw_task.get("priority", 50)),
        constraints=constraints,
        deadline=int(raw_task["deadline"]) if raw_task.get("deadline") is not None else None,
        skill_name=skill_name,
    )


def _normalize_budget(raw_budget: Any, defaults: Mapping[str, int] | None = None) -> dict[str, int]:
    base = dict(defaults or {"minerals": 0, "vespene": 0})
    if not isinstance(raw_budget, Mapping):
        return base
    base["minerals"] = int(raw_budget.get("minerals", base.get("minerals", 0)))
    base["vespene"] = int(raw_budget.get("vespene", base.get("vespene", 0)))
    return base


def _run_sync(awaitable):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError("app.runner.run cannot be called from an active event loop; use run_async instead.")


if __name__ == "__main__":
    phase_result = run()
    for instance_id, result in sorted(phase_result.items()):
        if isinstance(result, Phase4CycleResult):
            print(
                f"{instance_id}: phase4_status={result.verification_result.status}, "
                f"wakeup={result.wakeup_result.suggested_wakeup_cycle}, "
                f"replan={result.replan_result.should_replan}"
            )
        else:
            print(
                f"{instance_id}: approved={list(result.approved_task_ids)}, "
                f"rework={list(result.rework_task_ids)}, proposals={len(result.proposals)}"
            )
