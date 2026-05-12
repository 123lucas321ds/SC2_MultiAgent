from __future__ import annotations

import argparse
import inspect
import json
from dataclasses import dataclass, field
from pathlib import Path
import sys
from typing import Any

from collections.abc import Mapping

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parent.parent
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from app import runner as app_runner
    from runtime.game_instance import GameInstance, Phase4CycleResult
    from state.task_board import Task
else:
    from . import runner as app_runner
    from runtime.game_instance import GameInstance, Phase4CycleResult
    from state.task_board import Task


DEFAULT_REAL_GAME_CONFIG: dict[str, Any] = {
    "instance_id": "real_game_instance_01",
    "runtime_mode": "phase4",
    "cycle_interval_steps": 8,
    "verification_window_cycles": 5,
    "use_live_resource_budget": True,
    "resource_budget": {"minerals": 500, "vespene": 0},
    "realtime": False,
    "map_name": "AbyssalReefLE",
    "players": {
        "self": {"race": "Terran"},
        "opponent": {
            "type": "computer",
            "race": "Zerg",
            "difficulty": "Medium",
        },
    },
    "tasks": [],
}


@dataclass
class RuntimeLifecycleController:
    game_instance: GameInstance
    tasks: list[Task] = field(default_factory=list)
    runtime_mode: str = "phase4"
    cycle_interval_steps: int = 8
    verification_window_cycles: int = 5
    use_live_resource_budget: bool = True
    static_resource_budget: Mapping[str, int] = field(default_factory=lambda: {"minerals": 500, "vespene": 0})
    _started: bool = field(default=False, init=False)
    _tasks_registered: bool = field(default=False, init=False)
    _bound: bool = field(default=False, init=False)

    def on_start(self, bot_ai: Any) -> None:
        if not self._started:
            self.game_instance.boot()
            self._started = True

        self.game_instance.bind_bot_ai(bot_ai)
        self._bound = True

        if self.tasks and not self._tasks_registered:
            self.game_instance.register_tasks(self.tasks)
            self._tasks_registered = True

    async def on_step(self, bot_ai: Any, iteration: int) -> Phase4CycleResult | Any | None:
        if not self._started:
            self.on_start(bot_ai)

        interval = max(1, int(self.cycle_interval_steps))
        if int(iteration) % interval != 0:
            return None

        budget = self._resolve_budget(bot_ai)
        runtime_mode = str(self.runtime_mode).strip().lower()
        if runtime_mode in {"phase4", "phase5"}:
            return await _call_instance_cycle(
                self.game_instance,
                async_method_name="run_phase4_cycle_async",
                sync_method_name="run_phase4_cycle",
                resource_budget=budget,
                current_cycle=None,
                verification_window_cycles=max(1, int(self.verification_window_cycles)),
            )
        return await _call_instance_cycle(
            self.game_instance,
            async_method_name="run_cycle_async",
            sync_method_name="run_cycle",
            resource_budget=budget,
            current_cycle=None,
        )

    def on_end(self, result: Any | None = None) -> None:
        self._ensure_unbound()

    def _resolve_budget(self, bot_ai: Any) -> dict[str, int]:
        if not self.use_live_resource_budget:
            return {
                "minerals": int(self.static_resource_budget.get("minerals", 0)),
                "vespene": int(self.static_resource_budget.get("vespene", 0)),
            }
        return {
            "minerals": int(getattr(bot_ai, "minerals", 0)),
            "vespene": int(getattr(bot_ai, "vespene", 0)),
        }

    def _ensure_unbound(self) -> None:
        if self._bound:
            self.game_instance.unbind_bot_ai()
            self._bound = False


def build_runtime_lifecycle_bot_class(base_bot_cls: type, controller: RuntimeLifecycleController) -> type:
    class RuntimeLifecycleBot(base_bot_cls):  # type: ignore[misc, valid-type]
        async def on_start(self) -> None:
            controller.on_start(self)
            await _maybe_await_super(self, "on_start")

        async def on_step(self, iteration: int) -> None:
            await controller.on_step(self, iteration)
            await _maybe_await_super(self, "on_step", iteration)

        def on_end(self, result: Any) -> None:
            try:
                controller.on_end(result)
            finally:
                _call_super_sync(self, "on_end", result)

    RuntimeLifecycleBot.__name__ = "RuntimeLifecycleBot"
    return RuntimeLifecycleBot


async def _maybe_await_super(instance: Any, method_name: str, *args: Any) -> Any:
    method = getattr(super(instance.__class__, instance), method_name, None)
    if not callable(method):
        return None
    output = method(*args)
    if inspect.isawaitable(output):
        return await output
    return output


async def _call_instance_cycle(
    game_instance: GameInstance,
    *,
    async_method_name: str,
    sync_method_name: str,
    **kwargs: Any,
) -> Any:
    async_method = getattr(game_instance, async_method_name, None)
    if callable(async_method):
        result = async_method(**kwargs)
        if inspect.isawaitable(result):
            return await result
        return result

    sync_method = getattr(game_instance, sync_method_name, None)
    if not callable(sync_method):
        raise AttributeError(
            f"game_instance has neither {async_method_name} nor {sync_method_name}"
        )
    result = sync_method(**kwargs)
    if inspect.isawaitable(result):
        return await result
    return result


def _call_super_sync(instance: Any, method_name: str, *args: Any) -> Any:
    method = getattr(super(instance.__class__, instance), method_name, None)
    if not callable(method):
        return None
    return method(*args)


def run_real_game(config_path: str | Path | None = None) -> Any:
    config = load_real_game_config(config_path)

    from sc2 import maps, run_game  # type: ignore
    from sc2.bot_ai import BotAI  # type: ignore
    from sc2.data import Difficulty, Race  # type: ignore
    from sc2.player import Bot, Computer  # type: ignore

    map_name = str(config.get("map_name", DEFAULT_REAL_GAME_CONFIG["map_name"]))
    runtime_mode = str(config.get("runtime_mode", "phase4")).strip().lower()
    instance_id = str(config.get("instance_id", "real_game_instance_01")).strip() or "real_game_instance_01"

    game_instance = GameInstance(instance_id=instance_id)
    tasks = _parse_tasks(config.get("tasks", []), instance_id=instance_id)
    controller = RuntimeLifecycleController(
        game_instance=game_instance,
        tasks=tasks,
        runtime_mode=runtime_mode,
        cycle_interval_steps=int(config.get("cycle_interval_steps", 8)),
        verification_window_cycles=int(config.get("verification_window_cycles", 5)),
        use_live_resource_budget=bool(config.get("use_live_resource_budget", True)),
        static_resource_budget=_normalize_budget(config.get("resource_budget")),
    )
    runtime_bot_cls = build_runtime_lifecycle_bot_class(BotAI, controller)
    runtime_bot = runtime_bot_cls()

    players_cfg = config.get("players", {})
    if not isinstance(players_cfg, Mapping):
        players_cfg = {}
    self_cfg = players_cfg.get("self", {})
    opp_cfg = players_cfg.get("opponent", {})
    if not isinstance(self_cfg, Mapping):
        self_cfg = {}
    if not isinstance(opp_cfg, Mapping):
        opp_cfg = {}

    self_race = _parse_race(Race, self_cfg.get("race", "Terran"))
    opp_race = _parse_race(Race, opp_cfg.get("race", "Zerg"))
    opp_difficulty = _parse_difficulty(Difficulty, opp_cfg.get("difficulty", "Medium"))
    realtime = bool(config.get("realtime", False))

    players = [
        Bot(self_race, runtime_bot),
        Computer(opp_race, opp_difficulty),
    ]

    try:
        return run_game(maps.get(map_name), players, realtime=realtime)
    finally:
        controller.on_end(None)


def run_mode(mode: str, config_path: str | Path | None = None) -> int:
    normalized = str(mode).strip().lower()
    if normalized == "check":
        try:
            import sc2  # noqa: F401
        except Exception as exc:
            print(f"check_failed: sc2 import error: {type(exc).__name__}: {exc}")
            return 1
        print("check_ok: sc2 import available")
        return 0

    if normalized == "dry-run":
        results = app_runner.run(config_path=config_path)
        for instance_id, result in sorted(results.items()):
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
        return 0

    if normalized == "real":
        run_real_game(config_path=config_path)
        return 0

    print(f"unsupported mode: {mode}. expected one of [check, dry-run, real]")
    return 2


def load_real_game_config(config_path: str | Path | None = None) -> dict[str, Any]:
    path = Path(config_path) if config_path is not None else _default_real_game_config_path()
    if not path.exists():
        return dict(DEFAULT_REAL_GAME_CONFIG)
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"real game config must be a mapping: {path}")
    merged = dict(DEFAULT_REAL_GAME_CONFIG)
    merged.update(payload)
    return merged


def _default_real_game_config_path() -> Path:
    return Path(__file__).resolve().parent.parent / "configs" / "sc2_real_game.json"


def _parse_tasks(raw_tasks: Any, *, instance_id: str) -> list[Task]:
    if not isinstance(raw_tasks, list):
        return []
    tasks: list[Task] = []
    for raw_task in raw_tasks:
        if not isinstance(raw_task, Mapping):
            continue
        task_id = str(raw_task.get("task_id", "")).strip()
        goal = str(raw_task.get("goal", "")).strip()
        task_type = str(raw_task.get("task_type", "")).strip()
        if not task_id or not goal or not task_type:
            continue
        raw_constraints = raw_task.get("constraints", {})
        constraints = dict(raw_constraints) if isinstance(raw_constraints, Mapping) else {}
        raw_skill_name = raw_task.get("skill_name")
        skill_name = str(raw_skill_name).strip() if isinstance(raw_skill_name, str) else None
        tasks.append(
            Task(
                task_id=task_id,
                instance_id=instance_id,
                goal=goal,
                task_type=task_type,
                priority=int(raw_task.get("priority", 50)),
                constraints=constraints,
                deadline=int(raw_task["deadline"]) if raw_task.get("deadline") is not None else None,
                skill_name=skill_name,
            )
        )
    return tasks


def _normalize_budget(raw_budget: Any) -> dict[str, int]:
    if not isinstance(raw_budget, Mapping):
        return {"minerals": 500, "vespene": 0}
    return {
        "minerals": int(raw_budget.get("minerals", 500)),
        "vespene": int(raw_budget.get("vespene", 0)),
    }


def _parse_race(race_enum: Any, raw: Any) -> Any:
    token = str(raw).strip().split(".")[-1]
    normalized = token.upper()
    members = getattr(race_enum, "__members__", {})
    if normalized in members:
        return members[normalized]
    return getattr(race_enum, "Terran")


def _parse_difficulty(difficulty_enum: Any, raw: Any) -> Any:
    token = str(raw).strip().split(".")[-1]
    normalized = token.upper()
    members = getattr(difficulty_enum, "__members__", {})
    if normalized in members:
        return members[normalized]
    for name in ("Medium", "MEDIUM"):
        member = members.get(name)
        if member is not None:
            return member
    return next(iter(members.values()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="SC2_02 runtime entrypoint (check/dry-run/real).")
    parser.add_argument("--mode", default="dry-run", choices=["check", "dry-run", "real"])
    parser.add_argument(
        "--config",
        default=None,
        help=(
            "Config path. dry-run mode expects runner/system config. "
            "real mode expects sc2 real game config."
        ),
    )
    args = parser.parse_args(argv)
    return run_mode(mode=args.mode, config_path=args.config)


if __name__ == "__main__":
    raise SystemExit(main())
