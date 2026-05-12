from __future__ import annotations

from pathlib import Path
import unittest

from agents.main_agent import MainAgent
from agents.subagent_runtime import SubAgentRuntime
from arbitration.conflict_detector import ConflictDetector, ConflictType
from flows.arbitration_flow import ArbitrationFlow
from flows.proposal_flow import ProposalFlow
from skills.registry import SkillRegistry
from state.reservation_store import Reservation, ReservationStore
from state.task_board import Proposal, ProposalAction, Task, TaskBoard, TaskStatus
from tools.executor import ToolExecutor
from tools.registry import ToolRegistry


class TestPhase3Arbitration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.root = Path(__file__).resolve().parents[2]
        cls.tool_registry = ToolRegistry()
        cls.tool_registry.load_manifests_dir(cls.root / "tools" / "manifests")
        cls.tool_executor = ToolExecutor(cls.tool_registry)
        for tool_name in cls.tool_registry.list_names():
            cls.tool_executor.register_handler(tool_name, cls._mock_handler(tool_name))

        cls.skill_registry = SkillRegistry(tool_registry=cls.tool_registry)
        cls.skill_registry.load_from_dirs(
            cls.root / "skills" / "definitions" / "flows",
            cls.root / "skills" / "definitions" / "tool_lists",
        )
        cls.subagent_runtime = SubAgentRuntime(
            tool_registry=cls.tool_registry,
            skill_registry=cls.skill_registry,
            tool_executor=cls.tool_executor,
        )

    @staticmethod
    def _mock_handler(tool_name: str):
        def _handler(instance_id: str | None, inputs: dict):
            return {"ok": True, "tool_name": tool_name, "task_id": inputs.get("task_id")}

        return _handler

    def test_task_board_tracks_task_and_proposal_status(self) -> None:
        board = TaskBoard()
        task = Task(
            task_id="task_1",
            instance_id="game_001",
            goal="build depot",
            task_type="construct_structure",
            priority=60,
        )
        board.add_task(task)
        self.assertEqual(board.get_task("task_1").status, TaskStatus.PENDING)

        proposal = _build_proposal(task_id="task_1", proposal_id="proposal_1", slot_locks=("slot_1",))
        board.add_proposal(proposal)
        self.assertEqual(board.get_task("task_1").status, TaskStatus.PROPOSED)
        self.assertEqual(len(board.list_proposals("game_001")), 1)

    def test_conflict_detector_finds_slot_overlap(self) -> None:
        detector = ConflictDetector()
        left = _build_proposal(task_id="task_a", proposal_id="proposal_a", slot_locks=("slot_1",), priority=80)
        right = _build_proposal(task_id="task_b", proposal_id="proposal_b", slot_locks=("slot_1",), priority=20)
        conflicts = detector.detect([left, right], resource_budget={"minerals": 400, "vespene": 200})
        self.assertTrue(any(item.conflict_type == ConflictType.SLOT for item in conflicts))

    def test_arbitration_flow_reworks_lower_priority_proposal(self) -> None:
        flow = ArbitrationFlow()
        high = _build_proposal(task_id="task_high", proposal_id="proposal_high", slot_locks=("slot_1",), priority=90)
        low = _build_proposal(task_id="task_low", proposal_id="proposal_low", slot_locks=("slot_1",), priority=10)
        decision = flow.run(
            proposals=[high, low],
            resource_budget={"minerals": 500, "vespene": 500},
            reservation_store=None,
            current_cycle=0,
        )
        self.assertFalse(decision.approved)
        self.assertEqual(decision.approved_proposal_ids, ("proposal_high",))
        self.assertEqual(decision.rework_targets, ("task_low",))
        self.assertIn("task_low", decision.new_constraints)

    def test_reservation_store_conflict_triggers_rework(self) -> None:
        flow = ArbitrationFlow()
        store = ReservationStore()
        existing = Reservation(
            reservation_id="reservation::existing",
            instance_id="game_001",
            task_id="existing_task",
            slot_locks=("slot_2",),
            created_cycle=0,
            ttl_cycles=10,
        )
        ok, _ = store.try_reserve(existing, current_cycle=1)
        self.assertTrue(ok)

        proposal = _build_proposal(
            task_id="task_need_slot_2",
            proposal_id="proposal_slot_2",
            slot_locks=("slot_2",),
            priority=50,
        )
        decision = flow.run(
            proposals=[proposal],
            resource_budget={"minerals": 500, "vespene": 500},
            reservation_store=store,
            current_cycle=1,
        )
        self.assertFalse(decision.approved)
        self.assertEqual(decision.rework_targets, ("task_need_slot_2",))
        self.assertTrue(any(item.conflict_type == ConflictType.RESERVATION for item in decision.conflicts))

    def test_main_agent_phase3_cycle(self) -> None:
        board = TaskBoard()
        reservation_store = ReservationStore()
        main_agent = MainAgent(
            instance_id="game_001",
            subagent_runtime=self.subagent_runtime,
            task_board=board,
            proposal_flow=ProposalFlow(),
            arbitration_flow=ArbitrationFlow(),
            reservation_store=reservation_store,
            proposal_parallelism=2,
        )
        main_agent.register_tasks(
            [
                Task(
                    task_id="task_build_1",
                    instance_id="game_001",
                    goal="build barracks",
                    task_type="construct_structure",
                    priority=80,
                    constraints={
                        "slot_locks": ["slot_conflict"],
                        "resource_cost": {"minerals": 150, "vespene": 0},
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                ),
                Task(
                    task_id="task_build_2",
                    instance_id="game_001",
                    goal="build factory",
                    task_type="construct_structure",
                    priority=40,
                    constraints={
                        "slot_locks": ["slot_conflict"],
                        "resource_cost": {"minerals": 150, "vespene": 100},
                        "fallback_tool_name": "botai_build",
                        "max_reasoning_rounds": 1,
                        "max_tool_calls": 1,
                    },
                ),
            ]
        )
        cycle = main_agent.run_phase3_cycle(
            resource_budget={"minerals": 500, "vespene": 300},
            current_cycle=10,
        )
        self.assertEqual(len(cycle.proposals), 2)
        self.assertTrue(len(cycle.approved_task_ids) >= 1)
        self.assertEqual(cycle.rework_task_ids, ("task_build_2",))
        self.assertEqual(board.get_task("task_build_1").status, TaskStatus.APPROVED)
        self.assertEqual(board.get_task("task_build_2").status, TaskStatus.REWORK_REQUIRED)


def _build_proposal(
    task_id: str,
    proposal_id: str,
    slot_locks: tuple[str, ...],
    priority: int = 50,
) -> Proposal:
    action = ProposalAction(
        action_id=f"{proposal_id}::action",
        tool_name="botai_build",
        eta_start=0,
        eta_end=2,
        resource_cost={"minerals": 100, "vespene": 0},
        slot_locks=slot_locks,
        unit_locks=tuple(),
        position_locks=tuple(),
        must_do=True,
    )
    return Proposal(
        proposal_id=proposal_id,
        task_id=task_id,
        instance_id="game_001",
        priority=priority,
        actions=(action,),
        expected_value=float(priority),
    )


if __name__ == "__main__":
    unittest.main()
