from __future__ import annotations

import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from infra.db import DBClient, load_db_config
from infra.llm import LLMService, load_llm_config
from infra.logging import StructuredLogger, load_logging_config


class TestInfraLayers(unittest.TestCase):
    def test_llm_config_and_service(self) -> None:
        config = load_llm_config()
        self.assertEqual(config.provider, "openai_compatible")
        self.assertEqual(config.model, "qwen-plus")
        self.assertEqual(config.sticky_client_name, "qwen_plus")
        self.assertFalse(config.enable_live_calls)
        self.assertEqual(len(config.clients), 4)
        service = LLMService(config)
        request = service.build_request(
            prompt="build barracks",
            system_prompt="you are planner",
            metadata={"task_id": "task_1"},
        )
        self.assertEqual(request["provider"], "qwen")
        self.assertEqual(request["model"], "qwen-plus")
        self.assertEqual(request["input"]["user"], "build barracks")
        self.assertEqual(request["parameters"]["routing_mode"], "round_robin_all")
        self.assertEqual(request["metadata"]["task_id"], "task_1")
        health = service.healthcheck()
        self.assertTrue(health["ok"])
        self.assertEqual(health["clients_loaded"], 4)
        self.assertFalse(health["enable_live_calls"])

    def test_llm_async_planning_fallback(self) -> None:
        config = load_llm_config()
        service = LLMService(config)
        result = asyncio.run(
            service.plan_tools_for_react_async(
                task_payload={"task_id": "t_async", "goal": "test"},
                skill_payload={"skill_name": "build"},
                candidate_tools=("a_tool", "b_tool"),
                max_reasoning_rounds=2,
                max_tool_calls=2,
            )
        )
        self.assertTrue(result.ok)
        self.assertGreaterEqual(len(result.steps), 1)

    def test_db_config_and_client(self) -> None:
        config = load_db_config()
        self.assertEqual(config.engine, "neo4j")
        self.assertEqual(config.uri_env, "NEO4J_URI")
        self.assertEqual(config.database_default, "longgraphtest")
        client = DBClient(config)
        self.assertFalse(client.connected)
        info = client.connect()
        self.assertTrue(info["connected"])
        self.assertEqual(info["engine"], "neo4j")
        self.assertEqual(info["database"], "longgraphtest")
        self.assertIn("auth_configured", info)
        self.assertTrue(client.connected)
        health = client.healthcheck()
        self.assertTrue(health["ok"])
        self.assertTrue(str(health["uri"]).startswith("bolt://"))
        client.close()
        self.assertFalse(client.connected)

    def test_logging_config_and_structured_logger(self) -> None:
        config = load_logging_config()
        self.assertEqual(config.format, "json")
        self.assertGreaterEqual(len(config.sinks), 1)
        logger = StructuredLogger(name="unit-test", config=config)
        line = logger.info("hello logging", fields={"task_id": "task_2"})
        payload = json.loads(line)
        self.assertEqual(payload["logger"], "unit-test")
        self.assertEqual(payload["message"], "hello logging")
        self.assertEqual(payload["task_id"], "task_2")
        self.assertEqual(payload["service"], "SC2_02")
        health = logger.healthcheck()
        self.assertTrue(health["ok"])
        self.assertGreaterEqual(health["sink_count"], 1)
        logger.close()

    def test_structured_logger_jsonl_sink_and_level_filter(self) -> None:
        with TemporaryDirectory() as temp_dir:
            log_path = Path(temp_dir) / "runtime.log.jsonl"
            config_path = Path(temp_dir) / "logging.json"
            config_path.write_text(
                json.dumps(
                    {
                        "level": "WARNING",
                        "format": "json",
                        "include_timestamp": False,
                        "include_logger_name": True,
                        "default_fields": {"service": "sc2-test"},
                        "sinks": [
                            {
                                "type": "jsonl",
                                "path": str(log_path),
                                "enabled": True,
                            }
                        ],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
                encoding="utf-8",
            )

            logger = StructuredLogger.from_json(name="sink-test", config_path=config_path)
            _ = logger.info("below threshold")
            warning_line = logger.warning("written warning", fields={"task_id": "task_w"})
            logger.close()

            self.assertTrue(log_path.exists())
            lines = [line for line in log_path.read_text(encoding="utf-8").splitlines() if line.strip()]
            self.assertEqual(len(lines), 1)
            written_payload = json.loads(lines[0])
            self.assertEqual(written_payload["message"], "written warning")
            self.assertEqual(written_payload["task_id"], "task_w")
            self.assertEqual(written_payload["service"], "sc2-test")

            warning_payload = json.loads(warning_line)
            self.assertEqual(warning_payload["message"], "written warning")


if __name__ == "__main__":
    unittest.main()
