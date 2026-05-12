from __future__ import annotations

import argparse
from datetime import datetime
import json
from dataclasses import asdict, dataclass
from pathlib import Path
from time import perf_counter
import sys
from typing import Any

from collections.abc import Mapping

if __package__ in (None, ""):
    project_root = Path(__file__).resolve().parents[2]
    if str(project_root) not in sys.path:
        sys.path.insert(0, str(project_root))
    from runtime.game_instance import GameInstance
    from tools.executor import ToolExecutionRequest, ToolExecutionResult
else:
    from runtime.game_instance import GameInstance
    from tools.executor import ToolExecutionRequest, ToolExecutionResult


DEFAULT_CONFIG_PATH = Path("tests/simulation/configs/tool_test_live_config.json")
DEFAULT_REPORT_PATH = Path("runtime_state/tool_test_live_report.json")


@dataclass
class ToolCaseResult:
    case_id: str
    tool_name: str
    status: str
    duration_ms: float
    success: bool
    blocked_reason: str | None
    error: str | None
    note: str | None
    output: Mapping[str, Any] | None


class LiveToolTestController:
    def __init__(
        self,
        *,
        config: Mapping[str, Any],
        output_path: Path,
        project_root: Path,
    ) -> None:
        self.config = config
        self.output_path = output_path
        self.project_root = project_root
        self.instance_id = str(config.get("instance_id", "tool_test_live_instance_01"))
        self.skill_name = str(config.get("skill_name", "tool_test"))
        self.instance = GameInstance(instance_id=self.instance_id)
        self.allowed_tools: set[str] = set()
        self.results: list[ToolCaseResult] = []
        self.executed = False
        self.bound = False
        self.started_at = perf_counter()
        self.finished_at: float | None = None
        self.execute_iteration: int | None = None
        self.report: dict[str, Any] | None = None
        self.run_summaries: list[dict[str, Any]] = []
        self.run_count: int = 0
        self.last_run_iteration: int | None = None
        self._last_trigger_snapshot: dict[str, int] | None = None

        run_policy = config.get("run_policy", {})
        if not isinstance(run_policy, Mapping):
            run_policy = {}
        self.run_mode = str(run_policy.get("mode", "persistent")).strip().lower()
        if self.run_mode not in {"persistent", "once"}:
            self.run_mode = "persistent"
        self.first_trigger_iteration = int(
            run_policy.get("first_trigger_iteration", run_policy.get("execute_once_at_iteration", 8))
        )
        self.max_iterations = int(run_policy.get("max_iterations", 300))
        self.periodic_interval_iterations = max(1, int(run_policy.get("periodic_interval_iterations", 64)))
        self.max_runs = max(0, int(run_policy.get("max_runs", 0)))
        self.knowledge_every_n_runs = max(1, int(run_policy.get("knowledge_every_n_runs", 3)))

        event_cfg = run_policy.get("event_trigger", {})
        if not isinstance(event_cfg, Mapping):
            event_cfg = {}
        self.event_trigger_enabled = bool(event_cfg.get("enabled", True))
        self.event_thresholds = {
            "minerals": max(0, int(event_cfg.get("mineral_delta", 100))),
            "vespene": max(0, int(event_cfg.get("vespene_delta", 50))),
            "supply_used": max(0, int(event_cfg.get("supply_used_delta", 1))),
            "worker_count": max(0, int(event_cfg.get("worker_count_delta", 1))),
            "structure_count": max(0, int(event_cfg.get("structure_count_delta", 1))),
            "unit_count": max(0, int(event_cfg.get("unit_count_delta", 2))),
        }

        trace_cfg = config.get("trace", {})
        if not isinstance(trace_cfg, Mapping):
            trace_cfg = {}
        self.trace_enabled = bool(trace_cfg.get("enabled", True))
        self.trace_step_every_iteration = bool(trace_cfg.get("step_every_iteration", True))
        self.trace_print_inputs = bool(trace_cfg.get("print_inputs", True))
        self.trace_print_outputs = bool(trace_cfg.get("print_outputs", True))
        self.trace_max_preview_chars = max(120, int(trace_cfg.get("max_preview_chars", 1000)))

    async def on_start(self, bot_ai: Any) -> None:
        if self.bound:
            return
        self._trace("on_start.begin", instance_id=self.instance_id, skill_name=self.skill_name)
        self.instance.boot()
        self.instance.bind_bot_ai(bot_ai)
        self.bound = True
        self._load_tool_test_skill()
        self._trace(
            "on_start.bound",
            allowed_tool_count=len(self.allowed_tools),
            allowed_tools=sorted(self.allowed_tools),
        )

    async def on_step(self, bot_ai: Any, iteration: int) -> None:
        if not self.bound:
            await self.on_start(bot_ai)
        if self.run_mode == "once" and self.executed:
            return
        if self.trace_step_every_iteration:
            self._trace(
                "on_step.tick",
                iteration=int(iteration),
                minerals=int(getattr(bot_ai, "minerals", 0)),
                vespene=int(getattr(bot_ai, "vespene", 0)),
                supply_used=int(getattr(bot_ai, "supply_used", 0)),
                supply_cap=int(getattr(bot_ai, "supply_cap", 0)),
            )
        snapshot = self._capture_trigger_snapshot(bot_ai)
        should_run, trigger_reason = self._should_trigger_run(iteration=int(iteration), snapshot=snapshot)
        if not should_run:
            return

        if self.max_runs > 0 and self.run_count >= self.max_runs:
            self._trace(
                "on_step.max_runs_reached",
                run_count=self.run_count,
                max_runs=self.max_runs,
                iteration=int(iteration),
            )
            return

        self.run_count += 1
        self.execute_iteration = int(iteration)
        run_index = self.run_count
        self._trace(
            "on_step.trigger",
            iteration=self.execute_iteration,
            run_index=run_index,
            run_mode=self.run_mode,
            trigger_reason=trigger_reason,
        )
        start_result_index = len(self.results)
        await self._run_all_cases(run_index=run_index)
        run_results = self.results[start_result_index:]
        run_summary = _build_summary(run_results)
        self.run_summaries.append(
            {
                "run_index": run_index,
                "iteration": int(iteration),
                "trigger_reason": trigger_reason,
                "summary": run_summary,
            }
        )
        self.last_run_iteration = int(iteration)
        self._last_trigger_snapshot = snapshot
        if self.run_mode == "once":
            self.executed = True
        self.finished_at = perf_counter()
        self.report = self._build_report(extra={"interim": True, "last_trigger_reason": trigger_reason})
        self._write_report(self.report)

    def on_end(self, result: Any | None) -> None:
        self._trace("on_end.begin", result=str(result))
        if self.bound:
            self.instance.unbind_bot_ai()
            self.bound = False
            self._trace("on_end.unbound", instance_id=self.instance_id)
        self.finished_at = perf_counter()
        note = "game_ended_after_continuous_session"
        if self.run_count == 0:
            note = "game_ended_before_first_trigger"
        self.report = self._build_report(
            extra={
                "result": str(result),
                "note": note,
            }
        )
        self._write_report(self.report)
        if self.report is not None:
            self._trace("on_end.summary", summary=self.report.get("summary", {}), ok=self.report.get("ok"))

    async def _run_all_cases(self, *, run_index: int) -> None:
        self._trace("run_cases.begin", run_index=run_index)
        await self._run_direct_cases(run_index=run_index)
        await self._run_parallel_cases(run_index=run_index)
        await self._run_chain_cases(run_index=run_index)
        if self._should_run_knowledge(run_index):
            await self._run_knowledge_cases(run_index=run_index)
        else:
            self._trace(
                "run_knowledge.skip",
                run_index=run_index,
                reason=f"knowledge_every_n_runs={self.knowledge_every_n_runs}",
            )
        self._trace("run_cases.end", run_index=run_index, summary=_build_summary(self.results))

    async def _run_direct_cases(self, *, run_index: int) -> None:
        self._trace("run_direct.begin", run_index=run_index)
        direct_cases = self.config.get("direct_cases", [])
        if not isinstance(direct_cases, list):
            return
        for raw in direct_cases:
            if not isinstance(raw, Mapping):
                continue
            base_case_id = str(raw.get("case_id", "")).strip()
            tool_name = str(raw.get("tool_name", "")).strip()
            inputs = raw.get("inputs", {})
            if not base_case_id or not tool_name or not isinstance(inputs, Mapping):
                continue
            case_id = self._case_id(run_index=run_index, base_case_id=base_case_id)
            await self._execute_case(case_id=case_id, tool_name=tool_name, inputs=inputs)
        self._trace("run_direct.end", run_index=run_index)

    async def _run_parallel_cases(self, *, run_index: int) -> None:
        self._trace("run_parallel.begin", run_index=run_index)
        parallel_cases = self.config.get("parallel_cases", [])
        if not isinstance(parallel_cases, list):
            return
        for raw in parallel_cases:
            if not isinstance(raw, Mapping):
                continue
            batch_id = str(raw.get("case_id", "")).strip()
            requests_raw = raw.get("requests", [])
            if not batch_id or not isinstance(requests_raw, list):
                continue
            batch_case_id = self._case_id(run_index=run_index, base_case_id=batch_id)
            requests: list[ToolExecutionRequest] = []
            request_ids: list[str] = []
            for idx, request_raw in enumerate(requests_raw, start=1):
                if not isinstance(request_raw, Mapping):
                    continue
                tool_name = str(request_raw.get("tool_name", "")).strip()
                inputs = request_raw.get("inputs", {})
                if not tool_name or not isinstance(inputs, Mapping):
                    continue
                case_id = f"{batch_case_id}::{idx:02d}::{tool_name}"
                request_ids.append(case_id)
                requests.append(
                    ToolExecutionRequest(
                        tool_name=tool_name,
                        inputs=dict(inputs),
                        instance_id=self.instance_id,
                        task_id=f"tool_test::{case_id}",
                        agent_id="tool_test_agent",
                    )
                )
            if not requests:
                continue
            max_parallel = int(raw.get("max_parallel", 4))
            self._trace(
                "run_parallel.batch.begin",
                batch_id=batch_case_id,
                run_index=run_index,
                request_count=len(requests),
                max_parallel=max_parallel,
                tools=[req.tool_name for req in requests],
            )
            started = perf_counter()
            results = await self.instance.tool_executor.execute_many_async(
                requests=requests,
                allowed_tools=self.allowed_tools,
                max_parallel=max_parallel,
                partial_success=True,
            )
            duration_ms = (perf_counter() - started) * 1000.0
            for case_id, request, result in zip(request_ids, requests, results):
                case = self._to_case_result(
                    case_id=case_id,
                    tool_name=request.tool_name,
                    result=result,
                    duration_ms=duration_ms / max(1, len(results)),
                    skip_on_knowledge_env_issue=False,
                )
                self.results.append(case)
                self._trace_case_result(case=case, inputs=request.inputs)
            self._trace(
                "run_parallel.batch.end",
                batch_id=batch_case_id,
                run_index=run_index,
                duration_ms=round(duration_ms, 3),
            )
        self._trace("run_parallel.end", run_index=run_index)

    async def _run_chain_cases(self, *, run_index: int) -> None:
        self._trace("run_chain.begin", run_index=run_index)
        chain_cases = self.config.get("chain_cases", [])
        if not isinstance(chain_cases, list):
            return
        for raw in chain_cases:
            if not isinstance(raw, Mapping):
                continue
            base_case_id = str(raw.get("case_id", "")).strip()
            if not base_case_id:
                continue
            case_id = self._case_id(run_index=run_index, base_case_id=base_case_id)
            owned_tool = str(raw.get("owned_expansions_tool", "botai_read_owned_expansions")).strip()
            queue_tool = str(raw.get("queue_state_tool", "legacy_producer_read_queue_state")).strip()
            abilities_tool = str(raw.get("abilities_tool", "botai_get_available_abilities")).strip()
            self._trace(
                "run_chain.case.begin",
                case_id=case_id,
                run_index=run_index,
                owned_tool=owned_tool,
                queue_tool=queue_tool,
                abilities_tool=abilities_tool,
            )

            owned_case = await self._execute_case(
                case_id=f"{case_id}::owned_expansions",
                tool_name=owned_tool,
                inputs={},
            )
            queue_case = await self._execute_case(
                case_id=f"{case_id}::queue_state",
                tool_name=queue_tool,
                inputs={},
            )

            townhall_tag = _extract_first_townhall_tag(owned_case.output if owned_case is not None else None)
            if townhall_tag is None:
                townhall_tag = _extract_first_queue_structure_tag(queue_case.output if queue_case is not None else None)
            if townhall_tag is None:
                self._trace(
                    "run_chain.case.skip",
                    case_id=case_id,
                    run_index=run_index,
                    reason="townhall_tag_not_found",
                )
                self.results.append(
                    ToolCaseResult(
                        case_id=f"{case_id}::orders_by_townhall_tag",
                        tool_name="derived.orders_by_townhall_tag",
                        status="skipped",
                        duration_ms=0.0,
                        success=False,
                        blocked_reason=None,
                        error=None,
                        note="townhall_tag_not_found",
                        output=None,
                    )
                )
                self.results.append(
                    ToolCaseResult(
                        case_id=f"{case_id}::abilities_by_townhall_tag",
                        tool_name=abilities_tool,
                        status="skipped",
                        duration_ms=0.0,
                        success=False,
                        blocked_reason=None,
                        error=None,
                        note="townhall_tag_not_found",
                        output=None,
                    )
                )
                continue

            derived_orders = _extract_orders_by_structure_tag(
                queue_case.output if queue_case is not None else None,
                townhall_tag=townhall_tag,
            )
            self._trace(
                "run_chain.derived",
                case_id=case_id,
                run_index=run_index,
                townhall_tag=townhall_tag,
                derived_order_count=len(derived_orders),
            )
            self.results.append(
                ToolCaseResult(
                    case_id=f"{case_id}::orders_by_townhall_tag",
                    tool_name="derived.orders_by_townhall_tag",
                    status="passed",
                    duration_ms=0.0,
                    success=True,
                    blocked_reason=None,
                    error=None,
                    note="derived_from_queue_state",
                    output={
                        "townhall_tag": townhall_tag,
                        "order_count": len(derived_orders),
                        "orders": derived_orders,
                    },
                )
            )
            self._trace_case_result(case=self.results[-1], inputs={"townhall_tag": townhall_tag})
            await self._execute_case(
                case_id=f"{case_id}::abilities_by_townhall_tag",
                tool_name=abilities_tool,
                inputs={"unit_tags": [townhall_tag]},
            )
            self._trace("run_chain.case.end", case_id=case_id, run_index=run_index)
        self._trace("run_chain.end", run_index=run_index)

    async def _run_knowledge_cases(self, *, run_index: int) -> None:
        self._trace("run_knowledge.begin", run_index=run_index)
        knowledge_cases = self.config.get("knowledge_cases", [])
        if not isinstance(knowledge_cases, list):
            return
        for raw in knowledge_cases:
            if not isinstance(raw, Mapping):
                continue
            base_case_id = str(raw.get("case_id", "")).strip()
            tool_name = str(raw.get("tool_name", "")).strip()
            inputs = raw.get("inputs", {})
            if not base_case_id or not tool_name or not isinstance(inputs, Mapping):
                continue
            case_id = self._case_id(run_index=run_index, base_case_id=base_case_id)
            await self._execute_case(
                case_id=case_id,
                tool_name=tool_name,
                inputs=inputs,
                skip_on_knowledge_env_issue=True,
            )
        self._trace("run_knowledge.end", run_index=run_index)

    def _should_run_knowledge(self, run_index: int) -> bool:
        if run_index <= 1:
            return True
        return (run_index - 1) % self.knowledge_every_n_runs == 0

    @staticmethod
    def _case_id(*, run_index: int, base_case_id: str) -> str:
        return f"run_{run_index:03d}::{base_case_id}"

    def _capture_trigger_snapshot(self, bot_ai: Any) -> dict[str, int]:
        workers = getattr(bot_ai, "workers", [])
        structures = getattr(bot_ai, "structures", [])
        units = getattr(bot_ai, "units", [])
        return {
            "minerals": int(getattr(bot_ai, "minerals", 0)),
            "vespene": int(getattr(bot_ai, "vespene", 0)),
            "supply_used": int(getattr(bot_ai, "supply_used", 0)),
            "worker_count": len(list(workers)),
            "structure_count": len(list(structures)),
            "unit_count": len(list(units)),
        }

    def _should_trigger_run(self, *, iteration: int, snapshot: Mapping[str, int]) -> tuple[bool, str]:
        if self.run_mode == "once":
            if self.executed:
                return False, "once_already_executed"
            if iteration < self.first_trigger_iteration and iteration < self.max_iterations:
                return False, "once_waiting_first_trigger"
            if iteration >= self.first_trigger_iteration:
                return True, "once_first_trigger"
            return True, "once_fallback_max_iterations"

        if self.run_count == 0:
            if iteration >= self.first_trigger_iteration:
                return True, "persistent_first_trigger"
            if iteration >= self.max_iterations:
                return True, "persistent_fallback_max_iterations"
            return False, "persistent_waiting_first_trigger"

        if self.last_run_iteration is not None:
            if (iteration - self.last_run_iteration) >= self.periodic_interval_iterations:
                return True, f"persistent_periodic_interval_{self.periodic_interval_iterations}"

        if self.event_trigger_enabled and self._last_trigger_snapshot is not None:
            changed_keys = self._event_trigger_keys(
                previous=self._last_trigger_snapshot,
                current=snapshot,
            )
            if changed_keys:
                return True, "persistent_event_trigger:" + ",".join(changed_keys)

        return False, "persistent_no_trigger"

    def _event_trigger_keys(
        self,
        *,
        previous: Mapping[str, int],
        current: Mapping[str, int],
    ) -> list[str]:
        changed: list[str] = []
        for key, threshold in self.event_thresholds.items():
            if threshold <= 0:
                continue
            prev_value = int(previous.get(key, 0))
            cur_value = int(current.get(key, 0))
            if abs(cur_value - prev_value) >= threshold:
                changed.append(key)
        return changed

    async def _execute_case(
        self,
        *,
        case_id: str,
        tool_name: str,
        inputs: Mapping[str, Any],
        skip_on_knowledge_env_issue: bool = False,
    ) -> ToolCaseResult:
        self._trace_case_begin(case_id=case_id, tool_name=tool_name, inputs=inputs)
        started = perf_counter()
        result = await self.instance.tool_executor.execute_async(
            ToolExecutionRequest(
                tool_name=tool_name,
                inputs=dict(inputs),
                instance_id=self.instance_id,
                task_id=f"tool_test::{case_id}",
                agent_id="tool_test_agent",
            ),
            allowed_tools=self.allowed_tools,
        )
        duration_ms = (perf_counter() - started) * 1000.0
        case = self._to_case_result(
            case_id=case_id,
            tool_name=tool_name,
            result=result,
            duration_ms=duration_ms,
            skip_on_knowledge_env_issue=skip_on_knowledge_env_issue,
        )
        self.results.append(case)
        self._trace_case_result(case=case, inputs=inputs)
        return case

    @staticmethod
    def _to_case_result(
        *,
        case_id: str,
        tool_name: str,
        result: ToolExecutionResult,
        duration_ms: float,
        skip_on_knowledge_env_issue: bool,
    ) -> ToolCaseResult:
        note: str | None = None
        output = result.output
        if not result.success:
            status = "failed"
            if skip_on_knowledge_env_issue and _is_knowledge_env_error(result.error):
                status = "skipped"
                note = "knowledge_env_not_ready"
            return ToolCaseResult(
                case_id=case_id,
                tool_name=tool_name,
                status=status,
                duration_ms=duration_ms,
                success=result.success,
                blocked_reason=result.blocked_reason,
                error=result.error,
                note=note,
                output=output,
            )

        output_ok = True
        if isinstance(output, Mapping):
            output_ok = bool(output.get("ok", True))
            if not output_ok and skip_on_knowledge_env_issue:
                reason = _knowledge_skip_reason_from_output(output)
                if reason is not None:
                    return ToolCaseResult(
                        case_id=case_id,
                        tool_name=tool_name,
                        status="skipped",
                        duration_ms=duration_ms,
                        success=True,
                        blocked_reason=result.blocked_reason,
                        error=result.error,
                        note=reason,
                        output=output,
                    )

        return ToolCaseResult(
            case_id=case_id,
            tool_name=tool_name,
            status="passed" if output_ok else "failed",
            duration_ms=duration_ms,
            success=True,
            blocked_reason=result.blocked_reason,
            error=result.error,
            note=note,
            output=output,
        )

    def _load_tool_test_skill(self) -> None:
        skill_dirs = self.config.get("skill_dirs", {})
        if not isinstance(skill_dirs, Mapping):
            skill_dirs = {}
        flow_dir = self.project_root / str(skill_dirs.get("flow_dir", "skills/test_definitions/flows"))
        tool_list_dir = self.project_root / str(skill_dirs.get("tool_list_dir", "skills/test_definitions/tool_lists"))
        self.instance.skill_registry.load_from_dirs(flow_dir=flow_dir, tool_list_dir=tool_list_dir)
        spec = self.instance.skill_registry.get(self.skill_name)
        self.allowed_tools = set(spec.tool_list.allowlist)

    def _build_report(self, extra: Mapping[str, Any] | None = None) -> dict[str, Any]:
        summary = _build_summary(self.results)
        finished_at = self.finished_at if self.finished_at is not None else perf_counter()
        payload = {
            "ok": summary["failed"] == 0,
            "instance_id": self.instance_id,
            "skill_name": self.skill_name,
            "game_profile": dict(self.config.get("game_profile", {}))
            if isinstance(self.config.get("game_profile", {}), Mapping)
            else {},
            "execution": {
                "mode": "real_sc2_game_continuous",
                "run_mode": self.run_mode,
                "run_count": self.run_count,
                "execute_iteration": self.execute_iteration,
                "last_run_iteration": self.last_run_iteration,
                "duration_ms": (finished_at - self.started_at) * 1000.0,
            },
            "summary": summary,
            "run_summaries": list(self.run_summaries),
            "results": [asdict(item) for item in self.results],
        }
        if extra:
            payload["extra"] = dict(extra)
        return payload

    def _write_report(self, report: Mapping[str, Any]) -> None:
        self.output_path.parent.mkdir(parents=True, exist_ok=True)
        rendered = json.dumps(report, ensure_ascii=False, indent=2)
        self.output_path.write_text(rendered, encoding="utf-8")
        self._trace("report.written", output_path=str(self.output_path.resolve()))

    def _trace(self, event: str, **fields: Any) -> None:
        if not self.trace_enabled:
            return
        timestamp = datetime.now().strftime("%H:%M:%S")
        parts = [f"[TOOL_TEST][{timestamp}][{event}]"]
        for key in sorted(fields.keys()):
            value = fields[key]
            parts.append(f"{key}={_preview_value(value, max_chars=self.trace_max_preview_chars)}")
        print(" ".join(parts), flush=True)

    def _trace_case_begin(self, *, case_id: str, tool_name: str, inputs: Mapping[str, Any]) -> None:
        payload: dict[str, Any] = {"case_id": case_id, "tool_name": tool_name}
        if self.trace_print_inputs:
            payload["inputs"] = inputs
        self._trace("tool.call.begin", **payload)

    def _trace_case_result(self, *, case: ToolCaseResult, inputs: Mapping[str, Any] | None = None) -> None:
        payload: dict[str, Any] = {
            "case_id": case.case_id,
            "tool_name": case.tool_name,
            "status": case.status,
            "success": case.success,
            "duration_ms": round(case.duration_ms, 3),
            "blocked_reason": case.blocked_reason,
            "error": case.error,
            "note": case.note,
        }
        if self.trace_print_inputs and inputs is not None:
            payload["inputs"] = inputs
        if self.trace_print_outputs:
            payload["output"] = case.output
        self._trace("tool.call.end", **payload)


def _build_summary(results: list[ToolCaseResult]) -> dict[str, int]:
    passed = sum(1 for item in results if item.status == "passed")
    failed = sum(1 for item in results if item.status == "failed")
    skipped = sum(1 for item in results if item.status == "skipped")
    return {
        "total": len(results),
        "passed": passed,
        "failed": failed,
        "skipped": skipped,
    }


def _extract_first_townhall_tag(output: Mapping[str, Any] | None) -> int | None:
    if not isinstance(output, Mapping):
        return None
    rows = output.get("owned_expansions")
    if not isinstance(rows, list):
        return None
    for row in rows:
        if not isinstance(row, Mapping):
            continue
        townhall = row.get("townhall")
        if not isinstance(townhall, Mapping):
            continue
        tag = _coerce_int(townhall.get("tag"))
        if tag is not None:
            return tag
    return None


def _extract_first_queue_structure_tag(output: Mapping[str, Any] | None) -> int | None:
    if not isinstance(output, Mapping):
        return None
    queue = output.get("queue_state")
    if not isinstance(queue, list):
        return None
    for row in queue:
        if not isinstance(row, Mapping):
            continue
        tag = _coerce_int(row.get("structure_tag"))
        if tag is not None:
            return tag
    return None


def _extract_orders_by_structure_tag(output: Mapping[str, Any] | None, *, townhall_tag: int) -> list[Mapping[str, Any]]:
    if not isinstance(output, Mapping):
        return []
    queue = output.get("queue_state")
    if not isinstance(queue, list):
        return []
    for row in queue:
        if not isinstance(row, Mapping):
            continue
        tag = _coerce_int(row.get("structure_tag"))
        if tag != townhall_tag:
            continue
        orders = row.get("orders")
        if isinstance(orders, list):
            return [item for item in orders if isinstance(item, Mapping)]
        return []
    return []


def _coerce_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _preview_value(value: Any, *, max_chars: int) -> str:
    if value is None:
        return "null"
    if isinstance(value, (str, int, float, bool)):
        text = str(value)
    else:
        try:
            text = json.dumps(value, ensure_ascii=False, separators=(",", ":"))
        except Exception:
            text = repr(value)
    if len(text) <= max_chars:
        return text
    return text[: max_chars - 3] + "..."


def _is_knowledge_env_error(error: str | None) -> bool:
    text = str(error or "").lower()
    markers = (
        "neo4j python driver not available",
        "module named 'neo4j'",
        "serviceunavailable",
        "failed to establish connection",
        "connection refused",
    )
    return any(marker in text for marker in markers)


def _knowledge_skip_reason_from_output(output: Mapping[str, Any]) -> str | None:
    text = json.dumps(output, ensure_ascii=False).lower()
    if "neo4j" in text and "not available" in text:
        return "knowledge_env_not_ready"
    if "serviceunavailable" in text:
        return "knowledge_service_unavailable"
    if "connection refused" in text:
        return "knowledge_connection_refused"
    return None


def _load_config(config_path: str | Path | None) -> tuple[dict[str, Any], Path]:
    root = Path(__file__).resolve().parents[2]
    path = Path(config_path) if config_path is not None else (root / DEFAULT_CONFIG_PATH)
    if not path.is_absolute():
        path = (root / path).resolve()
    if not path.exists():
        raise FileNotFoundError(f"tool test config not found: {path}")
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise ValueError(f"tool test config must be a mapping: {path}")
    return payload, root


def _parse_enum_member(enum_type: Any, raw: Any, fallback_name: str) -> Any:
    token = str(raw).strip().split(".")[-1]
    normalized = token.upper()
    members = getattr(enum_type, "__members__", {})
    for key, value in members.items():
        if str(key).upper() == normalized:
            return value
    for key, value in members.items():
        if str(key).upper() == str(fallback_name).upper():
            return value
    return next(iter(members.values()))


def _build_env_skip_report(
    *,
    config: Mapping[str, Any],
    output_path: Path,
    error_text: str,
) -> dict[str, Any]:
    report = {
        "ok": True,
        "status": "skipped",
        "instance_id": str(config.get("instance_id", "tool_test_live_instance_01")),
        "skill_name": str(config.get("skill_name", "tool_test")),
        "game_profile": dict(config.get("game_profile", {}))
        if isinstance(config.get("game_profile", {}), Mapping)
        else {},
        "execution": {"mode": "real_sc2_game"},
        "summary": {
            "total": 0,
            "passed": 0,
            "failed": 0,
            "skipped": 0,
        },
        "results": [],
        "extra": {
            "note": "sc2_environment_unavailable_skip",
            "error": error_text,
        },
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def run_live_tool_test(
    *,
    config: Mapping[str, Any],
    output_path: Path,
    project_root: Path,
    strict_env: bool = False,
) -> int:
    try:
        from sc2 import maps  # type: ignore
        from sc2.bot_ai import BotAI  # type: ignore
        from sc2.data import Difficulty, Race  # type: ignore
        from sc2.player import Bot, Computer  # type: ignore
        try:
            from sc2.main import run_game  # type: ignore
        except Exception:
            from sc2 import run_game  # type: ignore
    except Exception as exc:
        report = _build_env_skip_report(
            config=config,
            output_path=output_path,
            error_text=f"{type(exc).__name__}: {exc}",
        )
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1 if strict_env else 0

    game_profile = config.get("game_profile", {})
    if not isinstance(game_profile, Mapping):
        game_profile = {}
    map_name = str(game_profile.get("map", "Simple64"))
    self_race = _parse_enum_member(Race, game_profile.get("self_race", "Race.Terran"), "TERRAN")
    enemy_race = _parse_enum_member(Race, game_profile.get("enemy_race", "Race.Random"), "RANDOM")
    enemy_difficulty = _parse_enum_member(
        Difficulty,
        game_profile.get("enemy_difficulty", "Difficulty.VeryEasy"),
        "VERYEASY",
    )
    realtime = bool(game_profile.get("realtime", False))

    controller = LiveToolTestController(
        config=config,
        output_path=output_path,
        project_root=project_root,
    )

    class ToolTestBot(BotAI):  # type: ignore[misc, valid-type]
        async def on_start(self) -> None:
            await controller.on_start(self)

        async def on_step(self, iteration: int) -> None:
            await controller.on_step(self, iteration)

        async def on_end(self, result: Any) -> None:
            controller.on_end(result)

    try:
        run_game(
            maps.get(map_name),
            [Bot(self_race, ToolTestBot()), Computer(enemy_race, enemy_difficulty)],
            realtime=realtime,
        )
    except Exception as exc:
        controller.finished_at = perf_counter()
        controller.report = controller._build_report(
            extra={
                "note": "run_game_exception",
                "error": f"{type(exc).__name__}: {exc}",
            }
        )
        controller._write_report(controller.report)
        print(json.dumps(controller.report, ensure_ascii=False, indent=2))
        return 1

    if controller.report is None:
        controller.finished_at = perf_counter()
        controller.report = controller._build_report()
        controller._write_report(controller.report)

    rendered = json.dumps(controller.report, ensure_ascii=False, indent=2)
    print(rendered)
    return 0 if bool(controller.report.get("ok")) else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run tool_test skill against a real SC2 game (ReadTools + KnowledgeTools fixed test set)."
    )
    parser.add_argument(
        "--config",
        default=None,
        help="JSON config path. Default: tests/simulation/configs/tool_test_live_config.json",
    )
    parser.add_argument(
        "--output",
        default=None,
        help="JSON report output path. Default: runtime_state/tool_test_live_report.json",
    )
    parser.add_argument(
        "--strict-env",
        action="store_true",
        help="Return non-zero when SC2 environment is unavailable. Default behavior is skip-with-report and return 0.",
    )
    parser.add_argument(
        "--trace",
        action="store_true",
        help="Force enable step-by-step console trace.",
    )
    parser.add_argument(
        "--no-trace",
        action="store_true",
        help="Disable step-by-step console trace.",
    )
    args = parser.parse_args(argv)

    config, project_root = _load_config(args.config)
    if args.trace and args.no_trace:
        raise ValueError("cannot set both --trace and --no-trace")
    trace_cfg = config.get("trace", {})
    if not isinstance(trace_cfg, Mapping):
        trace_cfg = {}
    trace_cfg_mutable = dict(trace_cfg)
    if args.trace:
        trace_cfg_mutable["enabled"] = True
    if args.no_trace:
        trace_cfg_mutable["enabled"] = False
    config["trace"] = trace_cfg_mutable

    output_path = Path(args.output) if args.output else (project_root / DEFAULT_REPORT_PATH)
    if not output_path.is_absolute():
        output_path = (project_root / output_path).resolve()
    return run_live_tool_test(
        config=config,
        output_path=output_path,
        project_root=project_root,
        strict_env=bool(args.strict_env),
    )


if __name__ == "__main__":
    raise SystemExit(main())
