from __future__ import annotations

from pathlib import Path
import unittest


class TestDirectoryLayout(unittest.TestCase):
    def test_target_blueprint_directories_exist(self) -> None:
        root = Path(__file__).resolve().parents[2]
        expected_dirs = [
            "app",
            "runtime",
            "agents",
            "flows",
            "skills",
            "tools",
            "state",
            "arbitration",
            "adapters",
            "infra",
            "configs",
            "tests/integration",
            "tests/simulation",
        ]
        missing = [item for item in expected_dirs if not (root / item).exists()]
        self.assertEqual(missing, [], f"missing expected directories: {missing}")


if __name__ == "__main__":
    unittest.main()
