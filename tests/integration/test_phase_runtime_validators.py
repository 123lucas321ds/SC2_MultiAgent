from __future__ import annotations

import unittest

from agents import (
    validate_phase2_runtime,
    validate_phase3_cycle,
    validate_phase4_cycle,
    validate_phase5_multi_instance,
    validate_phase8_observability,
)


class TestPhaseRuntimeValidators(unittest.TestCase):
    def test_phase2_runtime_validator(self) -> None:
        exit_code = validate_phase2_runtime.main()
        self.assertEqual(exit_code, 0)

    def test_phase3_cycle_validator(self) -> None:
        exit_code = validate_phase3_cycle.main()
        self.assertEqual(exit_code, 0)

    def test_phase4_cycle_validator(self) -> None:
        exit_code = validate_phase4_cycle.main()
        self.assertEqual(exit_code, 0)

    def test_phase5_multi_instance_validator(self) -> None:
        exit_code = validate_phase5_multi_instance.main()
        self.assertEqual(exit_code, 0)

    def test_phase8_observability_validator(self) -> None:
        exit_code = validate_phase8_observability.main()
        self.assertEqual(exit_code, 0)


if __name__ == "__main__":
    unittest.main()
