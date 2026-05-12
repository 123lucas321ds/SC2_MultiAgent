from __future__ import annotations

from pathlib import Path
import unittest

from infra.db.static_knowledge_store import load_unit_knowledge_records, parse_unit_knowledge_file


class TestStaticKnowledgeStoreParsing(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]
        cls.data_dir = cls.root / "data"

    def test_parse_single_file(self) -> None:
        record = parse_unit_knowledge_file(self.data_dir / "Protoss_Zealot.json")
        self.assertEqual(record.race, "Protoss")
        self.assertEqual(record.name, "Zealot")
        self.assertEqual(record.unit_id, "protoss::zealot")
        self.assertGreater(len(record.strong_against), 0)
        self.assertGreater(len(record.weak_against), 0)
        self.assertGreater(len(record.document_text), 20)

    def test_load_all_records(self) -> None:
        records = load_unit_knowledge_records(self.data_dir)
        self.assertEqual(len(records), 22)
        names = {record.name for record in records}
        self.assertIn("Marine", names)
        self.assertIn("Zergling", names)

    def test_properties_are_flattened_for_neo4j(self) -> None:
        record = parse_unit_knowledge_file(self.data_dir / "Protoss_Zealot.json")
        payload = record.to_node_properties()
        self.assertIn("attack_targets", payload)
        self.assertIn("unit_stats_defense", payload)
        self.assertIn("competitive_usage_vs_terran", payload)
        self.assertNotIn("attack", payload)


if __name__ == "__main__":
    unittest.main()
