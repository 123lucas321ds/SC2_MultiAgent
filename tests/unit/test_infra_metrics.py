from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from infra.metrics import MetricsConfig, MetricsService, load_metrics_config


class TestInfraMetrics(unittest.TestCase):
    def test_load_metrics_config(self) -> None:
        config = load_metrics_config()
        self.assertTrue(config.enabled)
        self.assertEqual(config.service, "SC2_02")
        self.assertGreaterEqual(config.flush_interval_sec, 1)
        self.assertTrue(config.sinks)
        self.assertEqual(config.sinks[0].type, "jsonl")

    def test_metrics_service_memory_sink(self) -> None:
        config = MetricsConfig.from_dict(
            {
                "enabled": True,
                "service": "SC2_02",
                "flush_interval_sec": 5,
                "default_tags": {"stage": "unit-test"},
                "high_cardinality_tag_keys": ["task_id"],
                "sampling": {"default_rate": 1.0},
                "sinks": [{"type": "memory", "enabled": True}],
            }
        )
        service = MetricsService(config=config)
        service.inc("tool.call.total", tags={"instance_id": "a", "task_id": "task-1"})
        service.observe_ms("tool.call.duration_ms", 10.5, tags={"instance_id": "a"})
        with service.timed("runtime.cycle.duration_ms", tags={"instance_id": "a"}):
            pass
        service.event("runtime.validation.ok", tags={"instance_id": "a"})

        summary = service.summary()
        self.assertEqual(summary["counters"]["tool.call.total"], 1.0)
        self.assertGreaterEqual(summary["histograms"]["tool.call.duration_ms"]["count"], 1)
        self.assertEqual(summary["events"]["runtime.validation.ok"], 1)
        memory_records = service.get_memory_records()
        self.assertGreaterEqual(len(memory_records), 4)
        self.assertNotIn("task_id", memory_records[0].tags)
        self.assertEqual(memory_records[0].fields["task_id"], "task-1")

    def test_metrics_service_jsonl_sink(self) -> None:
        with tempfile.TemporaryDirectory() as tmp_dir:
            target = Path(tmp_dir) / "metrics.jsonl"
            config = MetricsConfig.from_dict(
                {
                    "enabled": True,
                    "service": "SC2_02",
                    "flush_interval_sec": 5,
                    "default_tags": {"stage": "unit-test"},
                    "high_cardinality_tag_keys": [],
                    "sampling": {"default_rate": 1.0},
                    "sinks": [{"type": "jsonl", "path": str(target), "enabled": True}],
                }
            )
            service = MetricsService(config=config)
            service.inc("runtime.proposal.count", value=2)
            service.flush()
            service.close()
            self.assertTrue(target.exists())
            lines = target.read_text(encoding="utf-8").strip().splitlines()
            self.assertEqual(len(lines), 1)
            payload = json.loads(lines[0])
            self.assertEqual(payload["name"], "runtime.proposal.count")
            self.assertEqual(payload["kind"], "counter")
            self.assertEqual(payload["value"], 2.0)


if __name__ == "__main__":
    unittest.main()
