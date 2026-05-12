from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass, field
from pathlib import Path
import unittest

from runtime.bot_ai_registry import get_bound_bot_ai, unbind_bot_ai
from runtime.game_instance import GameInstance
from tools.game_read import build_game_basic_query_handlers


@dataclass
class _FakeEnum:
    name: str


@dataclass
class _FakeOrder:
    ability: _FakeEnum = field(default_factory=lambda: _FakeEnum("TRAIN_MARINE"))
    progress: float = 0.3
    target: str = "target"


@dataclass
class _FakeUnit:
    tag: int
    type_id: _FakeEnum = field(default_factory=lambda: _FakeEnum("MARINE"))
    position: tuple[float, float] = (1.0, 2.0)
    is_idle: bool = False
    is_ready: bool = True
    build_progress: float = 1.0
    is_worker: bool = False
    is_structure: bool = False
    is_collecting: bool = False
    is_returning: bool = False
    is_constructing_scv: bool = False
    orders: list[_FakeOrder] = field(default_factory=list)


class _FakeBotAI:
    def __init__(self) -> None:
        self.time = 12.3
        self.time_formatted = "00:12"
        self.step_time = {"step": 5}
        self.start_location = (10.0, 10.0)
        self.enemy_start_locations = [(90.0, 90.0)]
        self.expansion_locations_list = [(20.0, 20.0)]
        self.expansion_locations_dict = {(20.0, 20.0): [(21.0, 21.0)]}
        self.main_base_ramp = type(
            "_Ramp",
            (),
            {
                "top_center": (10.0, 11.0),
                "bottom_center": (9.0, 8.0),
                "corner_depots": [(8.0, 8.0), (12.0, 8.0)],
            },
        )()

        worker = _FakeUnit(tag=1, type_id=_FakeEnum("SCV"), is_worker=True, is_idle=True, is_collecting=False)
        worker2 = _FakeUnit(tag=2, type_id=_FakeEnum("SCV"), is_worker=True, is_idle=False, is_collecting=True)
        structure = _FakeUnit(tag=100, type_id=_FakeEnum("BARRACKS"), is_structure=True, is_idle=False)
        structure.orders = [_FakeOrder()]
        marine = _FakeUnit(tag=200, type_id=_FakeEnum("MARINE"), is_worker=False, is_structure=False, is_idle=True)
        enemy = _FakeUnit(tag=300, type_id=_FakeEnum("ZERGLING"), is_worker=False, is_structure=False, is_idle=False)

        self.workers = [worker, worker2]
        self.structures = [structure]
        self.units = [worker, worker2, marine]
        self.enemy_units = [enemy]
        self.owned_expansions = {(20.0, 20.0): structure}
        self.units_created = {"MARINE": 3}

    def can_afford(self, item_id, check_supply_cost=True):  # noqa: ANN001,ANN201
        return True

    def can_cast(self, unit, ability_id, target=None):  # noqa: ANN001,ANN201
        return unit is not None and ability_id is not None

    def can_feed(self, unit_type):  # noqa: ANN001,ANN201
        return True

    def can_place(self, structure_type, positions):  # noqa: ANN001,ANN201
        return [True for _ in positions]

    def can_place_single(self, structure_type, position):  # noqa: ANN001,ANN201
        return True

    def alert(self, alert_code):  # noqa: ANN001,ANN201
        return False

    def find_placement(self, structure_type, near, max_distance=20):  # noqa: ANN001,ANN201
        return (22.0, 23.0)

    def get_available_abilities(self, units, ignore_resource_requirements=False):  # noqa: ANN001,ANN201
        return [[_FakeEnum("MOVE")] for _ in units]

    def get_next_expansion(self):  # noqa: ANN201
        return (30.0, 30.0)

    def get_terrain_height(self, position):  # noqa: ANN001,ANN201
        return 2

    def get_terrain_z_height(self, position):  # noqa: ANN001,ANN201
        return 3

    def has_creep(self, position):  # noqa: ANN001,ANN201
        return False

    def in_map_bounds(self, position):  # noqa: ANN001,ANN201
        return True

    def in_pathing_grid(self, position):  # noqa: ANN001,ANN201
        return True

    def in_placement_grid(self, position):  # noqa: ANN001,ANN201
        return True

    def is_visible(self, position):  # noqa: ANN001,ANN201
        return True

    def already_pending(self, unit_type):  # noqa: ANN001,ANN201
        return 1

    def already_pending_upgrade(self, upgrade_id):  # noqa: ANN001,ANN201
        return 0.5

    def structure_type_build_progress(self, structure_type):  # noqa: ANN001,ANN201
        return 0.3

    def tech_requirement_progress(self, unit_type):  # noqa: ANN001,ANN201
        return 1.0

    def select_build_worker(self, near, force=False):  # noqa: ANN001,ANN201
        return self.workers[0]


class _FakeAsyncBotAI(_FakeBotAI):
    async def get_available_abilities(self, units, ignore_resource_requirements=False):  # noqa: ANN001,ANN201
        await asyncio.sleep(0.01)
        return [[_FakeEnum("MOVE")] for _ in units]


class TestGameBasicQueryTools(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]
        manifest_path = cls.root / "tools" / "manifests" / "game_basic_query_tools.json"
        with manifest_path.open("r", encoding="utf-8") as stream:
            payload = json.load(stream)
        cls.manifest_names = {item["name"] for item in payload["tools"]}

    def tearDown(self) -> None:
        unbind_bot_ai("test_instance")

    def test_handlers_cover_manifest(self) -> None:
        handlers = build_game_basic_query_handlers()
        self.assertEqual(set(handlers.keys()), self.manifest_names)

    def test_unbound_botai_returns_structured_error(self) -> None:
        handlers = build_game_basic_query_handlers()
        out = handlers["botai_can_afford"]("test_instance", {"item_id": "MARINE"})
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"], "bot_ai_unavailable")

    def test_bound_botai_can_query_tools(self) -> None:
        instance = GameInstance(instance_id="test_instance")
        fake = _FakeBotAI()
        instance.bind_bot_ai(fake)
        handlers = build_game_basic_query_handlers()

        afford = handlers["botai_can_afford"]("test_instance", {"item_id": "MARINE"})
        self.assertTrue(afford["ok"])
        self.assertTrue(afford["can_afford"])

        worker_pool = handlers["legacy_worker_read_worker_pool"]("test_instance", {})
        self.assertTrue(worker_pool["ok"])
        self.assertEqual(worker_pool["worker_pool"]["total_workers"], 2)

        abilities = handlers["botai_get_available_abilities"]("test_instance", {"unit_tags": [1]})
        self.assertTrue(abilities["ok"])
        self.assertEqual(abilities["per_unit_available_abilities"][0]["unit_tag"], 1)

        instance.unbind_bot_ai()
        self.assertIsNone(get_bound_bot_ai("test_instance"))

    def test_bound_botai_async_method_can_query_tools(self) -> None:
        instance = GameInstance(instance_id="test_instance")
        fake = _FakeAsyncBotAI()
        instance.bind_bot_ai(fake)
        handlers = build_game_basic_query_handlers()

        abilities = handlers["botai_get_available_abilities"]("test_instance", {"unit_tags": [1]})
        self.assertTrue(abilities["ok"])
        self.assertEqual(abilities["per_unit_available_abilities"][0]["unit_tag"], 1)


if __name__ == "__main__":
    unittest.main()
