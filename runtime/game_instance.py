from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping
from collections.abc import Sequence

from agents.main_agent import MainAgent, Phase3CycleResult
from infra.llm import LLMService
from infra.logging import StructuredLogger
from infra.metrics import MetricsConfig, MetricsService
from agents.subagent_runtime import SubAgentRuntime
from flows.arbitration_flow import ArbitrationFlow
from flows.execution_flow import ExecutionFlow, ExecutionFlowResult
from flows.proposal_flow import ProposalFlow
from flows.replan_flow import ReplanFlow, ReplanFlowResult
from flows.verification_flow import VerificationFlow, VerificationFlowResult
from flows.wakeup_flow import WakeupFlow, WakeupFlowResult
from runtime.bot_ai_registry import bind_bot_ai, get_bound_bot_ai, unbind_bot_ai
from runtime.wakeup_scheduler import WakeupEvent, WakeupScheduler
from runtime.instance_context import InstanceContext
from skills.registry import SkillRegistry
from state.decision_journal import (
    MainAgentContextCompressionPolicy,
    MainAgentDecisionRecord,
    load_main_agent_context_policy,
)
from state.state_hub import InstanceStateHub
from state.task_board import Task
from tools.executor import ToolExecutor
from tools.game_read import build_game_basic_query_handlers
from tools.game_act_primitive import build_primitive_action_handlers
from tools.game_act_composite import build_composite_action_handlers
from tools.knowledge import build_static_knowledge_handlers
from tools.registry import ToolRegistry
from tools.schemas import ToolSpec


@dataclass(frozen=True)
class RuntimePaths:
    project_root: Path
    tool_manifest_dir: Path
    skill_flow_dir: Path
    skill_tool_list_dir: Path

    @classmethod
    def from_project_root(cls, project_root: Path) -> "RuntimePaths":
        root = project_root.resolve()
        return cls(
            project_root=root,
            tool_manifest_dir=root / "tools" / "manifests",
            skill_flow_dir=root / "skills" / "definitions" / "flows",
            skill_tool_list_dir=root / "skills" / "definitions" / "tool_lists",
        )

    @classmethod
    def default(cls) -> "RuntimePaths":
        project_root = Path(__file__).resolve().parent.parent
        return cls.from_project_root(project_root)


@dataclass(frozen=True)
class Phase4CycleResult:
    phase3_result: Phase3CycleResult
    execution_result: ExecutionFlowResult
    verification_result: VerificationFlowResult
    wakeup_result: WakeupFlowResult
    replan_result: ReplanFlowResult
    verification_cycle: int


@dataclass
class GameInstance:
    """
    Instance-level runtime composition root.

    P2 goal:
    - Wire ToolRegistry / SkillRegistry / SubAgentRuntime / MainAgent into one instance.
    - Expose a stable entry for task registration and cycle execution.
    - Keep state stores behind an instance-scoped state hub.
    """

    instance_id: str
    runtime_paths: RuntimePaths | None = None
    proposal_parallelism: int = 4
    shared_tool_registry: ToolRegistry | None = None
    shared_skill_registry: SkillRegistry | None = None
    llm_service: LLMService | None = None
    metrics_service: MetricsService | None = None
    structured_logger: StructuredLogger | None = None
    main_agent_context_policy: MainAgentContextCompressionPolicy | None = None
    context: InstanceContext = field(init=False)
    state: InstanceStateHub = field(init=False)
    tool_registry: ToolRegistry = field(init=False)
    tool_executor: ToolExecutor = field(init=False)
    skill_registry: SkillRegistry = field(init=False)
    subagent_runtime: SubAgentRuntime = field(init=False)
    proposal_flow: ProposalFlow = field(init=False)
    arbitration_flow: ArbitrationFlow = field(init=False)
    execution_flow: ExecutionFlow = field(init=False)
    verification_flow: VerificationFlow = field(init=False)
    wakeup_flow: WakeupFlow = field(init=False)
    replan_flow: ReplanFlow = field(init=False)
    wakeup_scheduler: WakeupScheduler = field(init=False)
    main_agent: MainAgent = field(init=False)
    booted: bool = False
    current_cycle: int = 0

    def __post_init__(self) -> None:
        if self.runtime_paths is None:
            self.runtime_paths = RuntimePaths.default()
        if (self.shared_tool_registry is None) != (self.shared_skill_registry is None):
            raise ValueError("shared_tool_registry and shared_skill_registry must be set together")
        self.llm_service = self._initialize_llm_service(self.llm_service)
        self.metrics_service = self._initialize_metrics_service(self.metrics_service)
        self.structured_logger = self._initialize_logger(self.structured_logger, self.instance_id)
        self.main_agent_context_policy = self._initialize_main_agent_context_policy(self.main_agent_context_policy)
        self.context = InstanceContext(instance_id=self.instance_id)
        self.state = InstanceStateHub(instance_id=self.instance_id)
        self.state.main_agent_decision_journal.configure(
            policy=self.main_agent_context_policy,
            llm_service=self.llm_service,
        )

        if self.shared_tool_registry is not None:
            self.tool_registry = self.shared_tool_registry
        else:
            self.tool_registry = ToolRegistry()
            self.tool_registry.load_manifests_dir(self.runtime_paths.tool_manifest_dir)
        self.tool_executor = ToolExecutor(
            self.tool_registry,
            metrics_service=self.metrics_service,
            structured_logger=self.structured_logger,
        )
        self._register_default_tool_handlers()

        if self.shared_skill_registry is not None:
            self.skill_registry = self.shared_skill_registry
        else:
            self.skill_registry = SkillRegistry(tool_registry=self.tool_registry)
            self.skill_registry.load_from_dirs(
                self.runtime_paths.skill_flow_dir,
                self.runtime_paths.skill_tool_list_dir,
            )
        self.subagent_runtime = SubAgentRuntime(
            tool_registry=self.tool_registry,
            skill_registry=self.skill_registry,
            tool_executor=self.tool_executor,
            llm_service=self.llm_service,
            metrics_service=self.metrics_service,
            structured_logger=self.structured_logger,
        )
        self.proposal_flow = ProposalFlow()
        self.arbitration_flow = ArbitrationFlow()
        self.execution_flow = ExecutionFlow()
        self.verification_flow = VerificationFlow()
        self.wakeup_flow = WakeupFlow()
        self.replan_flow = ReplanFlow()
        self.wakeup_scheduler = WakeupScheduler()
        self.main_agent = MainAgent(
            instance_id=self.instance_id,
            subagent_runtime=self.subagent_runtime,
            task_board=self.state.task_board,
            proposal_flow=self.proposal_flow,
            arbitration_flow=self.arbitration_flow,
            reservation_store=self.state.reservation_store,
            proposal_parallelism=self.proposal_parallelism,
            runtime_context_provider=self.get_main_agent_runtime_context,
        )

    def boot(self) -> None:
        if self.booted:
            return
        self.booted = True
        self.state.publish(
            event_type="instance.booted",
            payload={"instance_id": self.instance_id},
        )

    def register_tasks(self, tasks: list[Task]) -> None:
        self.main_agent.register_tasks(tasks)
        self.state.publish(
            event_type="task.registered",
            payload={"instance_id": self.instance_id, "task_ids": [task.task_id for task in tasks]},
        )

    def bind_bot_ai(self, bot_ai: object) -> None:
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            loop = None
        bind_bot_ai(instance_id=self.instance_id, bot_ai=bot_ai, loop=loop)
        self.context.metadata["bot_ai_bound"] = True

    def unbind_bot_ai(self) -> None:
        unbind_bot_ai(instance_id=self.instance_id)
        self.context.metadata["bot_ai_bound"] = False

    async def run_cycle_async(
        self,
        resource_budget: Mapping[str, int],
        current_cycle: int | None = None,
    ) -> Phase3CycleResult:
        budget = self._begin_cycle(resource_budget=resource_budget, current_cycle=current_cycle)
        phase_tags = self._metric_tags(mode="phase3")
        with self.metrics_service.timed(
            name="runtime.cycle.duration_ms",
            tags=phase_tags,
            fields={"cycle": self.current_cycle},
        ):
            with self.metrics_service.timed(
                name="runtime.phase3.duration_ms",
                tags={**phase_tags, "step": "phase3"},
                fields={"cycle": self.current_cycle},
            ):
                result = await self.main_agent.run_phase3_cycle_async(
                    resource_budget=budget,
                    current_cycle=self.current_cycle,
                )
            self._emit_phase3_metrics(result, mode="phase3")
        self.state.publish(
            event_type="cycle.completed",
            payload={
                "instance_id": self.instance_id,
                "cycle": self.current_cycle,
                "approved_task_ids": list(result.approved_task_ids),
                "rework_task_ids": list(result.rework_task_ids),
            },
        )
        self.metrics_service.event(
            name="runtime.cycle.completed",
            tags=phase_tags,
            fields={
                "cycle": self.current_cycle,
                "approved_tasks": len(result.approved_task_ids),
                "rework_tasks": len(result.rework_task_ids),
            },
        )
        self.metrics_service.flush()
        return result

    def run_cycle(
        self,
        resource_budget: Mapping[str, int],
        current_cycle: int | None = None,
    ) -> Phase3CycleResult:
        return _run_sync(
            self.run_cycle_async(
                resource_budget=resource_budget,
                current_cycle=current_cycle,
            )
        )

    async def run_phase4_cycle_async(
        self,
        resource_budget: Mapping[str, int],
        current_cycle: int | None = None,
        verification_window_cycles: int = 5,
    ) -> Phase4CycleResult:
        budget = self._begin_cycle(resource_budget=resource_budget, current_cycle=current_cycle)
        cycle_runtime_context = await self._prepare_phase4_runtime_context_async()
        self.context.metadata["main_agent_runtime_context"] = cycle_runtime_context
        phase_tags = self._metric_tags(mode="phase4")
        with self.metrics_service.timed(
            name="runtime.cycle.duration_ms",
            tags=phase_tags,
            fields={"cycle": self.current_cycle},
        ):
            with self.metrics_service.timed(
                name="runtime.phase3.duration_ms",
                tags={**phase_tags, "step": "phase3"},
                fields={"cycle": self.current_cycle},
            ):
                phase3_result = await self.main_agent.run_phase3_cycle_async(
                    resource_budget=budget,
                    current_cycle=self.current_cycle,
                )
            self._emit_phase3_metrics(phase3_result, mode="phase4")

            with self.metrics_service.timed(
                name="runtime.phase4.execution.duration_ms",
                tags={**phase_tags, "step": "execution"},
                fields={"cycle": self.current_cycle},
            ):
                execution_result = await self.execution_flow.run_async(
                    proposals=phase3_result.proposals,
                    approved_proposal_ids=phase3_result.arbitration_decision.approved_proposal_ids,
                    tool_executor=self.tool_executor,
                    task_board=self.state.task_board,
                    instance_id=self.instance_id,
                    current_cycle=self.current_cycle,
                )
            verification_cycle = self.current_cycle + max(1, int(verification_window_cycles))
            with self.metrics_service.timed(
                name="runtime.phase4.verification.duration_ms",
                tags={**phase_tags, "step": "verification"},
                fields={"cycle": verification_cycle},
            ):
                verification_result = self.verification_flow.run(
                    execution_result=execution_result,
                    phase3_result=phase3_result,
                    task_board=self.state.task_board,
                )
            with self.metrics_service.timed(
                name="runtime.phase4.wakeup.duration_ms",
                tags={**phase_tags, "step": "wakeup"},
                fields={"cycle": verification_cycle},
            ):
                wakeup_result = self.wakeup_flow.run(
                    verification_result=verification_result,
                    current_cycle=verification_cycle,
                    default_window_cycles=max(1, int(verification_window_cycles)),
                )
            self.wakeup_scheduler.add(
                WakeupEvent(
                    instance_id=self.instance_id,
                    wakeup_cycle=wakeup_result.suggested_wakeup_cycle,
                    reason=verification_result.recommendation,
                )
            )
            with self.metrics_service.timed(
                name="runtime.phase4.replan.duration_ms",
                tags={**phase_tags, "step": "replan"},
                fields={"cycle": verification_cycle},
            ):
                replan_result = self.replan_flow.run(verification_result=verification_result)
            self._record_phase4_decision(
                cycle_runtime_context=cycle_runtime_context,
                phase3_result=phase3_result,
                execution_result=execution_result,
                verification_result=verification_result,
                wakeup_result=wakeup_result,
                replan_result=replan_result,
            )
            self._emit_phase4_metrics(
                execution_result=execution_result,
                verification_result=verification_result,
                replan_result=replan_result,
                verification_cycle=verification_cycle,
            )
        self.state.publish(
            event_type="phase4.cycle.completed",
            payload={
                "instance_id": self.instance_id,
                "cycle": self.current_cycle,
                "verification_cycle": verification_cycle,
                "approved_task_ids": list(phase3_result.approved_task_ids),
                "rework_task_ids": list(phase3_result.rework_task_ids),
                "verification_status": verification_result.status,
                "wakeup_cycle": wakeup_result.suggested_wakeup_cycle,
                "should_replan": replan_result.should_replan,
            },
        )
        self.metrics_service.event(
            name="runtime.cycle.completed",
            tags=phase_tags,
            fields={
                "cycle": self.current_cycle,
                "verification_cycle": verification_cycle,
                "verification_status": verification_result.status,
                "should_replan": replan_result.should_replan,
            },
        )
        self.metrics_service.flush()
        return Phase4CycleResult(
            phase3_result=phase3_result,
            execution_result=execution_result,
            verification_result=verification_result,
            wakeup_result=wakeup_result,
            replan_result=replan_result,
            verification_cycle=verification_cycle,
        )

    def run_phase4_cycle(
        self,
        resource_budget: Mapping[str, int],
        current_cycle: int | None = None,
        verification_window_cycles: int = 5,
    ) -> Phase4CycleResult:
        return _run_sync(
            self.run_phase4_cycle_async(
                resource_budget=resource_budget,
                current_cycle=current_cycle,
                verification_window_cycles=verification_window_cycles,
            )
        )

    def register_tool_handler(self, tool_name: str, handler) -> None:
        self.tool_executor.register_handler(tool_name, handler)

    def drain_events(self) -> list:
        return self.state.event_bus.drain()

    def pop_due_wakeup_events(self, current_cycle: int | None = None) -> list[WakeupEvent]:
        cycle = self.current_cycle if current_cycle is None else int(current_cycle)
        return self.wakeup_scheduler.pop_due(cycle)

    def get_main_agent_runtime_context(self) -> Mapping[str, Any]:
        payload = self.context.metadata.get("main_agent_runtime_context")
        if isinstance(payload, Mapping):
            return dict(payload)
        return {}

    def list_main_agent_decision_history(self, limit: int = 20) -> list[MainAgentDecisionRecord]:
        return self.state.main_agent_decision_journal.list_recent(self.instance_id, limit=limit)

    def latest_main_agent_decision_summary(self) -> Mapping[str, Any]:
        return self.state.main_agent_decision_journal.latest_summary(self.instance_id)

    def _begin_cycle(self, resource_budget: Mapping[str, int], current_cycle: int | None) -> dict[str, int]:
        if not self.booted:
            raise RuntimeError("instance must be booted before run_cycle")
        if current_cycle is None:
            self.current_cycle += 1
        else:
            self.current_cycle = int(current_cycle)
        normalized_budget = self._normalize_budget(resource_budget)
        self.state.record_snapshot(
            cycle=self.current_cycle,
            payload={"resource_budget": normalized_budget},
        )
        self.state.publish(
            event_type="cycle.started",
            payload={
                "instance_id": self.instance_id,
                "cycle": self.current_cycle,
                "resource_budget": normalized_budget,
            },
        )
        return normalized_budget

    @staticmethod
    def _normalize_budget(resource_budget: Mapping[str, int]) -> dict[str, int]:
        return {
            "minerals": int(resource_budget.get("minerals", 0)),
            "vespene": int(resource_budget.get("vespene", 0)),
        }

    def _register_default_tool_handlers(self) -> None:
        for spec in self.tool_registry.list_specs():
            self.tool_executor.register_handler(spec.name, _default_tool_handler(spec))
        # Override placeholders with BotAI-backed game read handlers where available.
        try:
            game_read_handlers = build_game_basic_query_handlers()
        except Exception:
            game_read_handlers = {}
        for tool_name, handler in game_read_handlers.items():
            if self.tool_registry.has(tool_name):
                self.tool_executor.register_handler(tool_name, handler)
        # Override placeholder handlers for primitive actions with BotAI-backed handlers.
        try:
            primitive_handlers = build_primitive_action_handlers()
        except Exception:
            primitive_handlers = {}
        for tool_name, handler in primitive_handlers.items():
            if self.tool_registry.has(tool_name):
                self.tool_executor.register_handler(tool_name, handler)
        # Override placeholder handlers for composite actions with BotAI-backed handlers.
        try:
            composite_handlers = build_composite_action_handlers()
        except Exception:
            composite_handlers = {}
        for tool_name, handler in composite_handlers.items():
            if self.tool_registry.has(tool_name):
                self.tool_executor.register_handler(tool_name, handler)
        # Override placeholder handlers for static knowledge queries with Neo4j-backed handlers.
        try:
            knowledge_handlers = build_static_knowledge_handlers()
        except Exception:
            knowledge_handlers = {}
        for tool_name, handler in knowledge_handlers.items():
            if self.tool_registry.has(tool_name):
                self.tool_executor.register_handler(tool_name, handler)

    @staticmethod
    def _initialize_llm_service(llm_service: LLMService | None) -> LLMService | None:
        if llm_service is not None:
            return llm_service
        try:
            return LLMService.from_json()
        except Exception:
            return None

    @staticmethod
    def _initialize_metrics_service(metrics_service: MetricsService | None) -> MetricsService:
        if metrics_service is not None:
            return metrics_service
        try:
            return MetricsService.from_json()
        except Exception:
            return MetricsService(
                config=MetricsConfig.from_dict(
                    {
                        "enabled": True,
                        "service": "SC2_02",
                        "flush_interval_sec": 10,
                        "default_tags": {"stage": "fallback"},
                        "high_cardinality_tag_keys": ["task_id", "proposal_id", "trace_id"],
                        "sampling": {"default_rate": 1.0},
                        "sinks": [{"type": "noop", "enabled": True}],
                    }
                )
            )

    @staticmethod
    def _initialize_logger(
        structured_logger: StructuredLogger | None,
        instance_id: str,
    ) -> StructuredLogger | None:
        if structured_logger is not None:
            return structured_logger
        try:
            return StructuredLogger.from_json(name=f"runtime.{instance_id}")
        except Exception:
            return None

    @staticmethod
    def _initialize_main_agent_context_policy(
        policy: MainAgentContextCompressionPolicy | None,
    ) -> MainAgentContextCompressionPolicy:
        if policy is not None:
            return policy
        try:
            return load_main_agent_context_policy()
        except Exception:
            return MainAgentContextCompressionPolicy()

    def _metric_tags(self, mode: str) -> dict[str, str]:
        return {
            "instance_id": self.instance_id,
            "mode": mode,
        }

    def _emit_phase3_metrics(self, result: Phase3CycleResult, mode: str) -> None:
        tags = self._metric_tags(mode)
        self.metrics_service.inc(
            "runtime.phase3.proposal.count",
            value=len(result.proposals),
            tags={**tags, "step": "proposal"},
            fields={"cycle": self.current_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase3.approved.count",
            value=len(result.approved_task_ids),
            tags={**tags, "step": "arbitration"},
            fields={"cycle": self.current_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase3.rework.count",
            value=len(result.rework_task_ids),
            tags={**tags, "step": "arbitration"},
            fields={"cycle": self.current_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase3.conflict.count",
            value=len(result.arbitration_decision.conflicts),
            tags={**tags, "step": "arbitration"},
            fields={"cycle": self.current_cycle},
        )
        self.metrics_service.event(
            "runtime.phase3.arbitration.decision",
            tags={
                **tags,
                "step": "arbitration",
                "approved": str(bool(result.arbitration_decision.approved)).lower(),
            },
            fields={
                "cycle": self.current_cycle,
                "proposal_count": len(result.proposals),
                "final_plan_size": len(result.arbitration_decision.final_plan),
                "reservation_errors": len(result.arbitration_decision.reservation_errors),
            },
        )

    def _emit_phase4_metrics(
        self,
        execution_result: ExecutionFlowResult,
        verification_result: VerificationFlowResult,
        replan_result: ReplanFlowResult,
        verification_cycle: int,
    ) -> None:
        tags = self._metric_tags(mode="phase4")
        self.metrics_service.inc(
            "runtime.phase4.execution.accepted_commands",
            value=execution_result.accepted_commands,
            tags={**tags, "step": "execution"},
            fields={"cycle": self.current_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.execution.rejected_commands",
            value=execution_result.rejected_commands,
            tags={**tags, "step": "execution"},
            fields={"cycle": self.current_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.execution.runtime_error.count",
            value=len(execution_result.runtime_errors),
            tags={**tags, "step": "execution"},
            fields={"cycle": self.current_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.verification.status.count",
            value=1,
            tags={**tags, "step": "verification", "status": verification_result.status},
            fields={"verification_cycle": verification_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.verification.accepted.count",
            value=len(verification_result.accepted_by_game),
            tags={**tags, "step": "verification"},
            fields={"verification_cycle": verification_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.verification.in_progress.count",
            value=len(verification_result.in_progress),
            tags={**tags, "step": "verification"},
            fields={"verification_cycle": verification_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.verification.failed.count",
            value=len(verification_result.failed),
            tags={**tags, "step": "verification"},
            fields={"verification_cycle": verification_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.verification.insufficient_evidence.count",
            value=len(verification_result.insufficient_evidence),
            tags={**tags, "step": "verification"},
            fields={"verification_cycle": verification_cycle},
        )
        self.metrics_service.set_gauge(
            "runtime.phase4.replan.flag",
            value=1.0 if replan_result.should_replan else 0.0,
            tags={**tags, "step": "replan"},
            fields={"verification_cycle": verification_cycle},
        )
        self.metrics_service.inc(
            "runtime.phase4.replan.targets.count",
            value=len(replan_result.target_task_ids),
            tags={**tags, "step": "replan"},
            fields={"verification_cycle": verification_cycle},
        )

    async def _prepare_phase4_runtime_context_async(self) -> dict[str, Any]:
        due_events = self.pop_due_wakeup_events(current_cycle=self.current_cycle)
        latest_record = self.state.main_agent_decision_journal.latest(self.instance_id)
        environment_snapshot = self._capture_environment_snapshot()
        previous_snapshot = latest_record.environment_snapshot if latest_record is not None else {}
        environment_delta = self.state.main_agent_decision_journal.compute_environment_delta(
            previous=previous_snapshot,
            current=environment_snapshot,
        )
        wake_reason = self._resolve_wake_reason(due_events=due_events)
        decision_history_context = await self.state.main_agent_decision_journal.build_runtime_context_async(
            self.instance_id
        )
        runtime_context = {
            "instance_id": self.instance_id,
            "cycle": self.current_cycle,
            "wake": {
                "reason": wake_reason,
                "due_events": [self._wakeup_event_to_payload(event) for event in due_events],
                "previous_wakeup_cycle": latest_record.cycle if latest_record is not None else None,
                "previous_wakeup_reason": latest_record.wake_reason if latest_record is not None else None,
            },
            "environment": {
                "game_time_seconds": environment_snapshot.get("game_time_seconds"),
                "snapshot": environment_snapshot,
                "delta_since_previous_decision": environment_delta,
            },
        }
        runtime_context.update(decision_history_context)
        return runtime_context

    def _record_phase4_decision(
        self,
        *,
        cycle_runtime_context: Mapping[str, Any],
        phase3_result: Phase3CycleResult,
        execution_result: ExecutionFlowResult,
        verification_result: VerificationFlowResult,
        wakeup_result: WakeupFlowResult,
        replan_result: ReplanFlowResult,
    ) -> None:
        wake_payload = cycle_runtime_context.get("wake", {})
        if not isinstance(wake_payload, Mapping):
            wake_payload = {}
        env_payload = cycle_runtime_context.get("environment", {})
        if not isinstance(env_payload, Mapping):
            env_payload = {}
        wake_events_payload = wake_payload.get("due_events", [])
        if not isinstance(wake_events_payload, Sequence):
            wake_events_payload = []
        snapshot_payload = env_payload.get("snapshot", {})
        if not isinstance(snapshot_payload, Mapping):
            snapshot_payload = {}
        delta_payload = env_payload.get("delta_since_previous_decision", {})
        if not isinstance(delta_payload, Mapping):
            delta_payload = {}
        game_time_seconds = self._to_float_or_none(env_payload.get("game_time_seconds"))

        record = MainAgentDecisionRecord(
            instance_id=self.instance_id,
            cycle=self.current_cycle,
            wake_reason=str(wake_payload.get("reason", "cycle_trigger")),
            wake_events=tuple(
                item for item in wake_events_payload if isinstance(item, dict)
            ),
            previous_wakeup_cycle=self._to_int_or_none(wake_payload.get("previous_wakeup_cycle")),
            previous_wakeup_reason=self._to_str_or_none(wake_payload.get("previous_wakeup_reason")),
            game_time_seconds=game_time_seconds,
            environment_snapshot=dict(snapshot_payload),
            environment_delta=dict(delta_payload),
            phase3_summary=self._build_phase3_summary(phase3_result),
            execution_summary=self._build_execution_summary(execution_result),
            verification_summary=self._build_verification_summary(verification_result),
            wakeup_summary=self._build_wakeup_summary(wakeup_result),
            replan_summary=self._build_replan_summary(replan_result),
            spawned_subagents=tuple(self._build_spawned_subagents(phase3_result)),
            subagent_return_summaries=tuple(self._build_subagent_return_summaries(phase3_result)),
        )
        self.state.main_agent_decision_journal.append(record)
        self.context.metadata["main_agent_runtime_context"] = {
            "instance_id": self.instance_id,
            "cycle": self.current_cycle,
            "decision_history": self.state.main_agent_decision_journal.build_runtime_context(
                self.instance_id
            ).get("decision_history", {}),
            "last_decision": record.to_summary(),
        }
        self.state.publish(
            event_type="main_agent.decision_recorded",
            payload={
                "instance_id": self.instance_id,
                "cycle": self.current_cycle,
                "wake_reason": record.wake_reason,
                "game_time_seconds": record.game_time_seconds,
                "verification_status": verification_result.status,
            },
        )

    def _capture_environment_snapshot(self) -> dict[str, Any]:
        bot_ai = get_bound_bot_ai(self.instance_id)
        if bot_ai is None:
            return {
                "game_time_seconds": None,
                "minerals": 0,
                "vespene": 0,
                "supply_used": 0,
                "supply_cap": 0,
                "worker_count": 0,
                "structure_count": 0,
                "unit_count": 0,
                "townhall_count": 0,
                "idle_worker_count": 0,
            }

        workers = getattr(bot_ai, "workers", [])
        structures = getattr(bot_ai, "structures", [])
        units = getattr(bot_ai, "units", [])
        townhalls = getattr(bot_ai, "townhalls", [])
        idle_workers = getattr(bot_ai, "idle_worker_count", None)
        if idle_workers is None:
            idle_workers = getattr(bot_ai, "idle_workers", None)
        return {
            "game_time_seconds": self._to_float_or_none(getattr(bot_ai, "time", None)),
            "minerals": int(getattr(bot_ai, "minerals", 0)),
            "vespene": int(getattr(bot_ai, "vespene", 0)),
            "supply_used": int(getattr(bot_ai, "supply_used", 0)),
            "supply_cap": int(getattr(bot_ai, "supply_cap", 0)),
            "worker_count": self._safe_count(workers),
            "structure_count": self._safe_count(structures),
            "unit_count": self._safe_count(units),
            "townhall_count": self._safe_count(townhalls),
            "idle_worker_count": self._safe_count(idle_workers),
        }

    def _resolve_wake_reason(self, *, due_events: list[WakeupEvent]) -> str:
        if due_events:
            return "scheduler"
        return "periodic"

    @staticmethod
    def _wakeup_event_to_payload(event: WakeupEvent) -> dict[str, Any]:
        return {
            "instance_id": event.instance_id,
            "wakeup_cycle": int(event.wakeup_cycle),
            "reason": str(event.reason),
        }

    @staticmethod
    def _safe_count(value: Any) -> int:
        if value is None:
            return 0
        if isinstance(value, bool):
            return int(value)
        if isinstance(value, (int, float)):
            return int(value)
        try:
            return len(value)
        except Exception:
            pass
        try:
            return len(list(value))
        except Exception:
            return 0

    @staticmethod
    def _to_int_or_none(value: Any) -> int | None:
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_float_or_none(value: Any) -> float | None:
        try:
            return float(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _to_str_or_none(value: Any) -> str | None:
        if value is None:
            return None
        text = str(value).strip()
        return text or None

    @staticmethod
    def _build_spawned_subagents(result: Phase3CycleResult) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for item in result.proposal_results:
            rows.append(
                {
                    "task_id": item.task_id,
                    "task_type": item.task_type,
                    "skill_name": item.skill_name,
                    "max_rounds_used": int(item.rounds_used),
                    "tool_calls_used": int(item.tool_calls_used),
                }
            )
        return rows

    @staticmethod
    def _build_subagent_return_summaries(result: Phase3CycleResult) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for item in result.proposal_results:
            rows.append(
                {
                    "task_id": item.task_id,
                    "final_status": item.final_status,
                    "termination_reason": item.termination_reason,
                    "summary": GameInstance._trim_text(item.summary, max_chars=240),
                    "actions_taken": list(item.actions_taken[:6]),
                    "observations_used": list(item.observations_used[:6]),
                    "failure_receipt_count": len(item.failure_receipts),
                }
            )
        return rows

    @staticmethod
    def _trim_text(value: Any, *, max_chars: int) -> str:
        text = str(value or "")
        if len(text) <= max_chars:
            return text
        return text[: max(8, int(max_chars) - 3)] + "..."

    @staticmethod
    def _build_phase3_summary(result: Phase3CycleResult) -> dict[str, Any]:
        return {
            "proposal_count": len(result.proposals),
            "proposal_result_count": len(result.proposal_results),
            "approved_task_ids": list(result.approved_task_ids),
            "rework_task_ids": list(result.rework_task_ids),
            "conflict_count": len(result.arbitration_decision.conflicts),
            "reservation_error_count": len(result.arbitration_decision.reservation_errors),
        }

    @staticmethod
    def _build_execution_summary(result: ExecutionFlowResult) -> dict[str, Any]:
        action_tools = sorted({receipt.tool_name for receipt in result.command_receipts})
        return {
            "accepted_commands": int(result.accepted_commands),
            "rejected_commands": int(result.rejected_commands),
            "executed_task_ids": list(result.executed_task_ids),
            "failed_task_ids": list(result.failed_task_ids),
            "runtime_errors": list(result.runtime_errors),
            "action_tools": action_tools,
        }

    @staticmethod
    def _build_verification_summary(result: VerificationFlowResult) -> dict[str, Any]:
        return {
            "status": result.status,
            "recommendation": result.recommendation,
            "accepted_by_game": list(result.accepted_by_game),
            "in_progress": list(result.in_progress),
            "failed": list(result.failed),
            "insufficient_evidence": list(result.insufficient_evidence),
            "root_causes": list(result.root_causes),
        }

    @staticmethod
    def _build_wakeup_summary(result: WakeupFlowResult) -> dict[str, Any]:
        return {
            "suggested_wakeup_cycle": int(result.suggested_wakeup_cycle),
            "watch_targets": list(result.watch_targets),
            "risk_hints": list(result.risk_hints),
            "preemptive_wakeup_conditions": list(result.preemptive_wakeup_conditions),
        }

    @staticmethod
    def _build_replan_summary(result: ReplanFlowResult) -> dict[str, Any]:
        return {
            "should_replan": bool(result.should_replan),
            "reason": result.reason,
            "target_task_ids": list(result.target_task_ids),
            "constraints_patch": dict(result.constraints_patch),
        }


def _default_tool_handler(spec: ToolSpec):
    def _handler(instance_id: str | None, inputs: Mapping[str, object]) -> Mapping[str, object]:
        return {
            "ok": True,
            "tool_name": spec.name,
            "instance_id": instance_id,
            "scope": spec.scope.value,
            "react_round": inputs.get("react_round"),
        }

    return _handler


def _run_sync(awaitable):
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return asyncio.run(awaitable)
    raise RuntimeError(
        "GameInstance sync API cannot run inside an active event loop; "
        "use run_cycle_async / run_phase4_cycle_async instead."
    )
