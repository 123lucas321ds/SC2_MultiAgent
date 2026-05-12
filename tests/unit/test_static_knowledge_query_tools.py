from __future__ import annotations

import asyncio
import unittest

from tools.knowledge.static_knowledge_query import StaticKnowledgeQueryService, build_static_knowledge_handlers


class _FakeStore:
    def __init__(self) -> None:
        self.connected = False

    def connect(self) -> None:
        self.connected = True

    def close(self) -> None:
        self.connected = False

    def query_unit_profile(self, unit_name: str, race: str | None = None):
        return {"unit_name": unit_name, "race": race}

    def query_unit_counters(self, unit_name: str, race: str | None = None):
        return {"unit_name": unit_name, "race": race, "strong_against": [], "weak_against": []}

    def query_unit_core_fields(self, unit_name: str, race: str | None = None):
        if unit_name.lower() != "zealot":
            return None
        return {
            "unit_name": "Zealot",
            "race": race or "Protoss",
            "Cost": {"mineral": 100, "vespene": 0, "game_time": 27.0, "supply": 2},
            "Attack": {"Targets": "Ground", "Damage": "8 (+1) (x2)"},
            "Unit stats": {"Defense": "100 50 1 (+1)", "Speed": "3.154.725 (+5.67 with Charge)"},
            "Strong against": ["Marauder", "Immortal", "Zergling"],
            "Weak against": ["Hellion", "Colossus", "Roach"],
            "Ability": None,
            "Upgrade": None,
        }

    def search_unit_knowledge(self, query: str, limit: int = 5):
        return [{"unit": {"name": "Zealot"}, "score": 1.0}]


class TestStaticKnowledgeQueryTools(unittest.TestCase):
    def setUp(self) -> None:
        self.service = StaticKnowledgeQueryService(store=_FakeStore())
        self.handlers = build_static_knowledge_handlers(self.service)

    def test_core_fields_handler_requires_unit_name(self) -> None:
        handler = self.handlers["knowledge_query_unit_core_fields"]
        output = asyncio.run(handler(None, {}))
        self.assertFalse(output["ok"])
        self.assertIn("unit_name is required", output["error"])

    def test_core_fields_handler_returns_required_sections(self) -> None:
        handler = self.handlers["knowledge_query_unit_core_fields"]
        output = asyncio.run(handler(None, {"unit_name": "Zealot", "race": "Protoss"}))
        self.assertTrue(output["ok"])
        result = output["result"]
        self.assertIsNotNone(result)
        assert result is not None
        self.assertIn("Cost", result)
        self.assertIn("Attack", result)
        self.assertIn("Unit stats", result)
        self.assertIn("Strong against", result)
        self.assertIn("Weak against", result)
        self.assertIn("Ability", result)
        self.assertIn("Upgrade", result)


if __name__ == "__main__":
    unittest.main()
