from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
import unittest

from runtime.bot_ai_registry import unbind_bot_ai
from runtime.game_instance import GameInstance
from tools.executor import ToolExecutionRequest
from tools.game_act_composite import build_composite_action_handlers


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
        payload = {"action": action, "args": args, "kwargs": kwargs}
        self.command_log.append(payload)
        return payload

    def build(self, structure_type, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("build", structure_type, target, queue=queue)

    def train(self, unit_type, queue=False):  # noqa: ANN001,ANN201
        return self._record("train", unit_type, queue=queue)

    def attack(self, target, queue=False):  # noqa: ANN001,ANN201
        return self._record("attack", target, queue=queue)


class _FakeBotAI:
    def __init__(self, marker: str) -> None:
        self.marker = marker
        self.build_log: list[dict] = []
        self.expand_log: list[dict] = []
        self.train_log: list[dict] = []
        self.distribute_log: list[dict] = []

        self.worker = _FakeUnit(1, type_name="SCV", is_worker=True)
        self.worker_2 = _FakeUnit(11, type_name="SCV", is_worker=True)
        self.marine = _FakeUnit(2, type_name="MARINE")
        self.marine_2 = _FakeUnit(12, type_name="MARINE")
        self.producer = _FakeUnit(3, type_name="BARRACKS", is_structure=True)
        self.enemy_a = _FakeUnit(800, type_name="ZERGLING")
        self.enemy_b = _FakeUnit(801, type_name="ROACH")

        self.workers = [self.worker, self.worker_2]
        self.structures = [self.producer]
        self.units = [self.worker, self.worker_2, self.marine, self.marine_2, self.producer]
        self.enemy_units = [self.enemy_a, self.enemy_b]
        self.enemy_structures = []
        self.townhalls = []
        self.vespene_geyser = []
        self.mineral_field = []
        self.gas_buildings = []

    def build(self, building, near, max_distance=20, build_worker=None):  # noqa: ANN001,ANN201
        payload = {
            "building": getattr(building, "name", str(building)),
            "near": near,
            "max_distance": max_distance,
            "build_worker": getattr(build_worker, "tag", None) if build_worker is not None else None,
            "marker": self.marker,
        }
        self.build_log.append(payload)
        return True

    def distribute_workers(self, resource_ratio=2):  # noqa: ANN001,ANN201
        payload = {"resource_ratio": resource_ratio, "marker": self.marker}
        self.distribute_log.append(payload)
        return {"moved_workers": 2}

    def expand_now(self, building=None, max_distance=10, location=None):  # noqa: ANN001,ANN201
        payload = {
            "building": getattr(building, "name", None) if building is not None else None,
            "max_distance": max_distance,
            "location": location,
            "marker": self.marker,
        }
        self.expand_log.append(payload)
        return True

    def train(self, unit_type, amount=1, closest_to=None):  # noqa: ANN001,ANN201
        payload = {
            "unit_type": getattr(unit_type, "name", str(unit_type)),
            "amount": amount,
            "closest_to": closest_to,
            "marker": self.marker,
        }
        self.train_log.append(payload)
        return int(amount)

    def select_build_worker(self, near, force=False):  # noqa: ANN001,ANN201
        return self.worker


class TestCompositeActionTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]
        manifest_path = cls.root / "tools" / "manifests" / "composite_action_tools.json"
        with manifest_path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
        cls.manifest_names = {item["name"] for item in payload["tools"]}

    def tearDown(self) -> None:
        for instance_id in ("test_composite_a", "test_composite_b", "test_composite_runtime"):
            unbind_bot_ai(instance_id)

    def test_handlers_cover_manifest(self) -> None:
        handlers = build_composite_action_handlers()
        self.assertEqual(set(handlers.keys()), self.manifest_names)

    def test_unbound_botai_returns_structured_error(self) -> None:
        handlers = build_composite_action_handlers()
        out = handlers["botai_build"]("test_composite_a", {"building": "BARRACKS", "near": {"x": 10, "y": 10}})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "bot_ai_unavailable")

    def test_bound_botai_composite_actions_execute(self) -> None:
        instance = GameInstance(instance_id="test_composite_a")
        bot = _FakeBotAI(marker="A")
        instance.bind_bot_ai(bot)
        handlers = build_composite_action_handlers()

        build_out = handlers["botai_build"](
            "test_composite_a",
            {"building": "BARRACKS", "near": {"x": 10, "y": 10}, "max_distance": 15},
        )
        self.assertTrue(build_out["ok"])
        self.assertTrue(build_out["accepted"])
        self.assertEqual(len(bot.build_log), 1)

        reserve_ok = handlers["legacy_building_reserve_position"](
            "test_composite_a",
            {"position": {"x": 20, "y": 20}, "structure_type": "SUPPLYDEPOT", "reservation_ttl": 3, "react_round": 1},
        )
        self.assertTrue(reserve_ok["ok"])
        self.assertIn("reservation_id", reserve_ok)

        reserve_conflict = handlers["legacy_building_reserve_position"](
            "test_composite_a",
            {"position": {"x": 20, "y": 20}, "structure_type": "SUPPLYDEPOT", "react_round": 1},
        )
        self.assertFalse(reserve_conflict["ok"])
        self.assertEqual(reserve_conflict["error"], "position_already_reserved")

        assign_out = handlers["legacy_worker_assign_build_task"](
            "test_composite_a",
            {"worker_tag": 1, "structure_type": "SUPPLYDEPOT", "position": {"x": 25, "y": 25}},
        )
        self.assertTrue(assign_out["ok"])
        self.assertEqual(bot.worker.command_log[-1]["action"], "build")

        focus_out = handlers["legacy_combat_issue_focus_fire"](
            "test_composite_a",
            {"unit_tags": [2, 12], "target_tags": [800, 801], "round_robin": True},
        )
        self.assertTrue(focus_out["ok"])
        self.assertEqual(focus_out["accepted_count"], 2)
        self.assertEqual(bot.marine.command_log[-1]["action"], "attack")
        self.assertEqual(bot.marine_2.command_log[-1]["action"], "attack")

    def test_instance_isolation_uses_own_botai(self) -> None:
        instance_a = GameInstance(instance_id="test_composite_a")
        instance_b = GameInstance(instance_id="test_composite_b")
        bot_a = _FakeBotAI(marker="A")
        bot_b = _FakeBotAI(marker="B")
        instance_a.bind_bot_ai(bot_a)
        instance_b.bind_bot_ai(bot_b)
        handlers = build_composite_action_handlers()

        out_a = handlers["botai_expand_now"]("test_composite_a", {"max_distance": 12})
        out_b = handlers["botai_expand_now"]("test_composite_b", {"max_distance": 8})
        self.assertTrue(out_a["ok"])
        self.assertTrue(out_b["ok"])
        self.assertEqual(len(bot_a.expand_log), 1)
        self.assertEqual(len(bot_b.expand_log), 1)
        self.assertEqual(bot_a.expand_log[0]["max_distance"], 12)
        self.assertEqual(bot_b.expand_log[0]["max_distance"], 8)

    def test_game_instance_registers_composite_handlers(self) -> None:
        instance = GameInstance(instance_id="test_composite_runtime")
        result = instance.tool_executor.execute(
            ToolExecutionRequest(
                tool_name="botai_train",
                inputs={"unit_type": "MARINE"},
                instance_id="test_composite_runtime",
            )
        )
        self.assertTrue(result.success)
        assert result.output is not None
        self.assertFalse(result.output["ok"])
        self.assertEqual(result.output["error"], "bot_ai_unavailable")


if __name__ == "__main__":
    unittest.main()
