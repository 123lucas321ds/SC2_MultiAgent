from __future__ import annotations

import asyncio
import unittest

from app.run_game import RuntimeLifecycleController, build_runtime_lifecycle_bot_class
from runtime.bot_ai_registry import get_bound_bot_ai, unbind_bot_ai


class _FakeGameInstance:
    def __init__(self, instance_id: str) -> None:
        self.instance_id = instance_id
        self.booted = False
        self.bound_bot = None
        self.registered_tasks = []
        self.phase3_calls = 0
        self.phase4_calls = 0
        self.last_budget = None

    def boot(self) -> None:
        self.booted = True

    def bind_bot_ai(self, bot_ai: object) -> None:
        from runtime.bot_ai_registry import bind_bot_ai

        self.bound_bot = bot_ai
        bind_bot_ai(self.instance_id, bot_ai)

    def unbind_bot_ai(self) -> None:
        from runtime.bot_ai_registry import unbind_bot_ai as _unbind

        _unbind(self.instance_id)
        self.bound_bot = None

    def register_tasks(self, tasks) -> None:  # noqa: ANN001
        self.registered_tasks.extend(tasks)

    def run_cycle(self, resource_budget, current_cycle=None):  # noqa: ANN001
        self.phase3_calls += 1
        self.last_budget = dict(resource_budget)
        return {"mode": "phase3"}

    def run_phase4_cycle(self, resource_budget, current_cycle=None, verification_window_cycles=5):  # noqa: ANN001
        self.phase4_calls += 1
        self.last_budget = dict(resource_budget)
        return {"mode": "phase4", "verification_window_cycles": verification_window_cycles}


class _FakeBotBase:
    def __init__(self) -> None:
        self.super_on_start_called = False
        self.super_on_step_called = False
        self.super_on_end_called = False
        self.minerals = 123
        self.vespene = 45

    async def on_start(self) -> None:
        self.super_on_start_called = True

    async def on_step(self, iteration: int) -> None:
        self.super_on_step_called = True

    def on_end(self, result) -> None:  # noqa: ANN001
        self.super_on_end_called = True


class TestAppRunGameLifecycle(unittest.TestCase):
    def tearDown(self) -> None:
        unbind_bot_ai("test_instance")
        unbind_bot_ai("test_instance_bot")

    def test_controller_auto_bind_and_unbind(self) -> None:
        instance = _FakeGameInstance("test_instance")
        controller = RuntimeLifecycleController(
            game_instance=instance,  # type: ignore[arg-type]
            tasks=[],
            runtime_mode="phase4",
            cycle_interval_steps=2,
            verification_window_cycles=7,
            use_live_resource_budget=True,
        )
        bot = _FakeBotBase()

        controller.on_start(bot)
        self.assertTrue(instance.booted)
        self.assertIs(get_bound_bot_ai("test_instance"), bot)

        first = asyncio.run(controller.on_step(bot, iteration=1))
        self.assertIsNone(first)

        second = asyncio.run(controller.on_step(bot, iteration=2))
        self.assertIsNotNone(second)
        self.assertEqual(instance.phase4_calls, 1)
        self.assertEqual(instance.last_budget, {"minerals": 123, "vespene": 45})

        controller.on_end(None)
        self.assertIsNone(get_bound_bot_ai("test_instance"))

    def test_runtime_lifecycle_bot_class_hooks_super_and_controller(self) -> None:
        instance = _FakeGameInstance("test_instance_bot")
        controller = RuntimeLifecycleController(
            game_instance=instance,  # type: ignore[arg-type]
            tasks=[],
            runtime_mode="phase3",
            cycle_interval_steps=1,
            use_live_resource_budget=False,
            static_resource_budget={"minerals": 500, "vespene": 0},
        )
        bot_cls = build_runtime_lifecycle_bot_class(_FakeBotBase, controller)
        bot = bot_cls()

        asyncio.run(bot.on_start())
        self.assertTrue(bot.super_on_start_called)
        self.assertIs(get_bound_bot_ai("test_instance_bot"), bot)

        asyncio.run(bot.on_step(1))
        self.assertTrue(bot.super_on_step_called)
        self.assertEqual(instance.phase3_calls, 1)
        self.assertEqual(instance.last_budget, {"minerals": 500, "vespene": 0})

        bot.on_end("Victory")
        self.assertTrue(bot.super_on_end_called)
        self.assertIsNone(get_bound_bot_ai("test_instance_bot"))


if __name__ == "__main__":
    unittest.main()
