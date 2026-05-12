from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
import unittest

from runtime.bot_ai_registry import unbind_bot_ai
from runtime.game_instance import GameInstance
from tools.executor import ToolExecutionRequest
from tools.game_act_primitive import build_primitive_action_handlers


@dataclass
class _FakeEnum:
    name: str


class _FakeUnit:
    def __init__(
        self,
        tag: int,
        *,
        type_name: str,
        is_worker: bool = False,
        is_structure: bool = False,
        is_idle: bool = True,
        is_ready: bool = True,
    ) -> None:
        self.tag = tag
        self.type_id = _FakeEnum(type_name)
        self.is_worker = is_worker
        self.is_structure = is_structure
        self.is_idle = is_idle
        self.is_ready = is_ready
        self.position = (float(tag), float(tag))
        self.command_log: list[dict] = []

    def _record(self, action: str, *args, **kwargs):  # noqa: ANN002,ANN003,ANN201
        payload = {
            "action": action,
            "args": args,
            "kwargs": kwargs,
        }
        self.command_log.append(payload)
        return payload

    def attack(self, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("attack", target, queue=queue)

    def move(self, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("move", target, queue=queue)

    def patrol(self, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("patrol", target, queue=queue)

    def hold_position(self, queue=False):  # noqa: ANN201
        return self._record("hold_position", queue=queue)

    def stop(self, queue=False):  # noqa: ANN201
        return self._record("stop", queue=queue)

    def gather(self, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("gather", target, queue=queue)

    def repair(self, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("repair", target, queue=queue)

    def return_resource(self, queue=False):  # noqa: ANN201
        return self._record("return_resource", queue=queue)

    def smart(self, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("smart", target, queue=queue)

    def build(self, build_type, target=None, queue=False):  # noqa: ANN001,ANN201
        if target is None:
            return self._record("build", build_type, queue=queue)
        return self._record("build", build_type, target, queue=queue)

    def build_gas(self, geyser, queue=False):  # noqa: ANN001,ANN201
        return self._record("build_gas", geyser, queue=queue)

    def train(self, unit_type, queue=False):  # noqa: ANN001,ANN201
        return self._record("train", unit_type, queue=queue)

    def research(self, upgrade, queue=False):  # noqa: ANN001,ANN201
        return self._record("research", upgrade, queue=queue)

    def warp_in(self, unit_type, position, queue=False):  # noqa: ANN001,ANN201
        return self._record("warp_in", unit_type, position, queue=queue)

    def build_techlab(self, queue=False):  # noqa: ANN201
        return self._record("build_techlab", queue=queue)

    def build_reactor(self, queue=False):  # noqa: ANN201
        return self._record("build_reactor", queue=queue)

    def lift(self, queue=False):  # noqa: ANN201
        return self._record("lift", queue=queue)

    def land(self, position, queue=False):  # noqa: ANN001,ANN201
        return self._record("land", position, queue=queue)

    def cancel_train(self):  # noqa: ANN201
        return self._record("cancel_train")

    def __call__(self, ability, target=None, queue=False):  # noqa: ANN001,ANN201
        return self._record("use_ability", ability, target, queue=queue)


class _FakeBotAI:
    def __init__(self, marker: str) -> None:
        self.marker = marker
        self.chat_log: list[dict] = []
        self.research_log: list[object] = []

        self.worker = _FakeUnit(1, type_name="SCV", is_worker=True)
        self.marine = _FakeUnit(2, type_name="MARINE")
        self.structure = _FakeUnit(3, type_name="BARRACKS", is_structure=True)
        self.warpgate = _FakeUnit(4, type_name="WARPGATE", is_structure=True)
        self.geyser = _FakeUnit(501, type_name="VESPENEGEYSER")
        self.mineral = _FakeUnit(601, type_name="MINERALFIELD")
        self.repair_target = _FakeUnit(701, type_name="SUPPLYDEPOT", is_structure=True, is_ready=False)

        self.workers = [self.worker]
        self.structures = [self.structure, self.warpgate, self.repair_target]
        self.units = [self.worker, self.marine, self.structure, self.warpgate]
        self.enemy_units = []
        self.enemy_structures = []
        self.townhalls = []
        self.vespene_geyser = [self.geyser]
        self.mineral_field = [self.mineral]
        self.gas_buildings = []

    def chat_send(self, message, team_only=False):  # noqa: ANN001,ANN201
        payload = {"message": message, "team_only": team_only, "marker": self.marker}
        self.chat_log.append(payload)
        return True

    def research(self, upgrade):  # noqa: ANN001,ANN201
        self.research_log.append(upgrade)
        return self.structure


class TestPrimitiveActionTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]
        manifest_path = cls.root / "tools" / "manifests" / "primitive_action_tools.json"
        with manifest_path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
        cls.manifest_names = {item["name"] for item in payload["tools"]}

    def tearDown(self) -> None:
        for instance_id in ("test_primitive_a", "test_primitive_b", "test_runtime_bind"):
            unbind_bot_ai(instance_id)

    def test_handlers_cover_manifest(self) -> None:
        handlers = build_primitive_action_handlers()
        self.assertEqual(set(handlers.keys()), self.manifest_names)

    def test_unbound_botai_returns_structured_error(self) -> None:
        handlers = build_primitive_action_handlers()
        out = handlers["unit_cmd_move"]("test_primitive_a", {"unit_tag": 2, "destination": {"x": 3, "y": 4}})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "bot_ai_unavailable")

    def test_bound_botai_actions_execute(self) -> None:
        instance = GameInstance(instance_id="test_primitive_a")
        bot = _FakeBotAI(marker="A")
        instance.bind_bot_ai(bot)
        handlers = build_primitive_action_handlers()

        sent = handlers["botai_chat_send"]("test_primitive_a", {"message": "gl hf", "team_only": True})
        self.assertTrue(sent["ok"])
        self.assertTrue(sent["sent"])
        self.assertEqual(bot.chat_log[0]["message"], "gl hf")

        move = handlers["unit_cmd_move"]("test_primitive_a", {"unit_tag": 2, "destination": {"x": 11, "y": 22}})
        self.assertTrue(move["ok"])
        self.assertEqual(bot.marine.command_log[-1]["action"], "move")

        gather = handlers["legacy_worker_assign_gather"](
            "test_primitive_a",
            {"worker_tag": 1, "resource_tag": 601},
        )
        self.assertTrue(gather["ok"])
        self.assertEqual(bot.worker.command_log[-1]["action"], "gather")

        research = handlers["botai_research"]("test_primitive_a", {"upgrade_type": "STIMPACK"})
        self.assertTrue(research["ok"])
        self.assertTrue(research["started"])

        ability = handlers["unit_cmd_use_ability"](
            "test_primitive_a",
            {"unit_tag": 2, "ability_id": "EFFECT_STIM", "target": {"x": 8, "y": 9}},
        )
        self.assertTrue(ability["ok"])
        self.assertEqual(bot.marine.command_log[-1]["action"], "use_ability")

    def test_instance_isolation_uses_own_botai(self) -> None:
        instance_a = GameInstance(instance_id="test_primitive_a")
        instance_b = GameInstance(instance_id="test_primitive_b")
        bot_a = _FakeBotAI(marker="A")
        bot_b = _FakeBotAI(marker="B")
        instance_a.bind_bot_ai(bot_a)
        instance_b.bind_bot_ai(bot_b)
        handlers = build_primitive_action_handlers()

        out_a = handlers["unit_cmd_move"]("test_primitive_a", {"unit_tag": 2, "destination": {"x": 1, "y": 2}})
        out_b = handlers["unit_cmd_move"]("test_primitive_b", {"unit_tag": 2, "destination": {"x": 9, "y": 9}})
        self.assertTrue(out_a["ok"])
        self.assertTrue(out_b["ok"])

        self.assertEqual(len(bot_a.marine.command_log), 1)
        self.assertEqual(len(bot_b.marine.command_log), 1)
        self.assertNotEqual(bot_a.marine.command_log[0]["args"], bot_b.marine.command_log[0]["args"])

    def test_game_instance_registers_primitive_handlers(self) -> None:
        instance = GameInstance(instance_id="test_runtime_bind")
        result = instance.tool_executor.execute(
            ToolExecutionRequest(
                tool_name="unit_cmd_stop",
                inputs={"unit_tag": 2},
                instance_id="test_runtime_bind",
            )
        )
        self.assertTrue(result.success)
        assert result.output is not None
        self.assertFalse(result.output["ok"])
        self.assertEqual(result.output["error"], "bot_ai_unavailable")


if __name__ == "__main__":
    unittest.main()
