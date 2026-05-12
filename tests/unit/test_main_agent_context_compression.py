from __future__ import annotations

import asyncio
import unittest

from state.decision_journal import (
    MainAgentContextCompressionPolicy,
    MainAgentDecisionJournal,
    MainAgentDecisionRecord,
)


def _make_record(*, instance_id: str, cycle: int, wake_reason: str) -> MainAgentDecisionRecord:
    return MainAgentDecisionRecord(
        instance_id=instance_id,
        cycle=cycle,
        wake_reason=wake_reason,
        game_time_seconds=float(cycle) * 3.0,
        environment_snapshot={"minerals": 50 + cycle, "worker_count": 12 + (cycle % 3)},
        environment_delta={"minerals": 1, "worker_count": 0},
        phase3_summary={
            "approved_task_ids": [f"task_{cycle}"],
            "rework_task_ids": [],
        },
        execution_summary={
            "action_tools": ["botai_build", "botai_get_minerals"],
        },
        verification_summary={
            "status": "accepted_by_game" if cycle % 4 else "in_progress",
            "recommendation": "continue",
        },
        wakeup_summary={"suggested_wakeup_cycle": cycle + 2},
        replan_summary={"should_replan": bool(cycle % 9 == 0), "target_task_ids": []},
        spawned_subagents=(
            {
                "task_id": f"task_{cycle}",
                "task_type": "construct_structure",
                "skill_name": "build_skill",
            },
        ),
        subagent_return_summaries=(
            {
                "task_id": f"task_{cycle}",
                "final_status": "ok",
                "termination_reason": "goal_reached",
                "summary": f"done_{cycle}",
            },
        ),
    )


class TestMainAgentContextCompression(unittest.TestCase):
    def test_full_history_is_kept_in_runtime(self) -> None:
        journal = MainAgentDecisionJournal()
        for cycle in range(1, 301):
            journal.append(
                _make_record(
                    instance_id="ctx_full_history",
                    cycle=cycle,
                    wake_reason="scheduler" if cycle % 2 == 0 else "periodic",
                )
            )
        rows = journal.list_recent("ctx_full_history", limit=500)
        self.assertEqual(len(rows), 300)
        self.assertEqual(rows[0].cycle, 1)
        self.assertEqual(rows[-1].cycle, 300)

    def test_layered_compression_uses_50_30_20_shape(self) -> None:
        policy = MainAgentContextCompressionPolicy(
            context_budget_tokens=12000,
            trigger_tokens=10,
            old_segment_ratio=0.5,
            mid_segment_ratio=0.3,
            recent_segment_ratio=0.2,
            old_target_records=5,
            mid_target_records=6,
            parallel_compression=True,
        )
        journal = MainAgentDecisionJournal(policy=policy)
        for cycle in range(1, 101):
            journal.append(
                _make_record(
                    instance_id="ctx_compress_100",
                    cycle=cycle,
                    wake_reason="scheduler" if cycle % 3 == 0 else "periodic",
                )
            )

        context = asyncio.run(journal.build_runtime_context_async("ctx_compress_100"))
        history = context["decision_history"]
        self.assertTrue(history["compression"]["triggered"])
        self.assertTrue(history["compression"]["applied"])
        self.assertEqual(len(history["older_compressed_records"]), 5)
        self.assertEqual(len(history["mid_compressed_records"]), 6)
        self.assertEqual(len(history["recent_raw_records"]), 20)

        first_older = history["older_compressed_records"][0]
        self.assertIn("source_cycle_start", first_older)
        self.assertIn("source_cycle_end", first_older)
        self.assertLessEqual(first_older["source_cycle_start"], first_older["source_cycle_end"])

        latest = history["latest"]
        self.assertEqual(latest["cycle"], 100)


if __name__ == "__main__":
    unittest.main()

