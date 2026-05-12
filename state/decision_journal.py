from __future__ import annotations

import asyncio
import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class MainAgentContextCompressionPolicy:
    model: str = "qwen3.5-plus"
    context_budget_tokens: int = 12000
    trigger_tokens: int = 12000
    old_segment_ratio: float = 0.5
    mid_segment_ratio: float = 0.3
    recent_segment_ratio: float = 0.2
    old_target_records: int = 5
    mid_target_records: int = 6
    parallel_compression: bool = True

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "MainAgentContextCompressionPolicy":
        model = str(payload.get("model", "qwen3.5-plus")).strip() or "qwen3.5-plus"
        context_budget_tokens = _coerce_positive_int(payload.get("context_budget_tokens", 12000), 12000)
        trigger_tokens = _coerce_positive_int(payload.get("trigger_tokens", context_budget_tokens), context_budget_tokens)
        if trigger_tokens > context_budget_tokens:
            trigger_tokens = context_budget_tokens

        raw_ratios = payload.get("segment_ratios", {})
        old_ratio = 0.5
        mid_ratio = 0.3
        recent_ratio = 0.2
        if isinstance(raw_ratios, Mapping):
            old_ratio = _coerce_ratio(raw_ratios.get("old", 0.5), fallback=0.5)
            mid_ratio = _coerce_ratio(raw_ratios.get("mid", 0.3), fallback=0.3)
            recent_ratio = _coerce_ratio(raw_ratios.get("recent", 0.2), fallback=0.2)
        total_ratio = old_ratio + mid_ratio + recent_ratio
        if total_ratio <= 0:
            old_ratio, mid_ratio, recent_ratio = 0.5, 0.3, 0.2
            total_ratio = 1.0
        old_ratio /= total_ratio
        mid_ratio /= total_ratio
        recent_ratio /= total_ratio

        return cls(
            model=model,
            context_budget_tokens=context_budget_tokens,
            trigger_tokens=trigger_tokens,
            old_segment_ratio=old_ratio,
            mid_segment_ratio=mid_ratio,
            recent_segment_ratio=recent_ratio,
            old_target_records=_coerce_positive_int(payload.get("old_target_records", 5), 5),
            mid_target_records=_coerce_positive_int(payload.get("mid_target_records", 6), 6),
            parallel_compression=bool(payload.get("parallel_compression", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "model": self.model,
            "context_budget_tokens": self.context_budget_tokens,
            "trigger_tokens": self.trigger_tokens,
            "segment_ratios": {
                "old": self.old_segment_ratio,
                "mid": self.mid_segment_ratio,
                "recent": self.recent_segment_ratio,
            },
            "old_target_records": self.old_target_records,
            "mid_target_records": self.mid_target_records,
            "parallel_compression": self.parallel_compression,
        }


def load_main_agent_context_policy(config_path: str | Path | None = None) -> MainAgentContextCompressionPolicy:
    path = (
        Path(config_path)
        if config_path is not None
        else Path(__file__).resolve().parent.parent / "configs" / "main_agent_context.json"
    )
    if not path.exists():
        return MainAgentContextCompressionPolicy()
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, Mapping):
        raise TypeError(f"main agent context config root must be object: {path}")
    return MainAgentContextCompressionPolicy.from_dict(payload)


@dataclass(frozen=True)
class MainAgentDecisionRecord:
    instance_id: str
    cycle: int
    wake_reason: str
    wake_events: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    previous_wakeup_cycle: int | None = None
    previous_wakeup_reason: str | None = None
    game_time_seconds: float | None = None
    environment_snapshot: dict[str, Any] = field(default_factory=dict)
    environment_delta: dict[str, Any] = field(default_factory=dict)
    phase3_summary: dict[str, Any] = field(default_factory=dict)
    execution_summary: dict[str, Any] = field(default_factory=dict)
    verification_summary: dict[str, Any] = field(default_factory=dict)
    wakeup_summary: dict[str, Any] = field(default_factory=dict)
    replan_summary: dict[str, Any] = field(default_factory=dict)
    spawned_subagents: tuple[dict[str, Any], ...] = field(default_factory=tuple)
    subagent_return_summaries: tuple[dict[str, Any], ...] = field(default_factory=tuple)

    def to_summary(self) -> dict[str, Any]:
        return {
            "cycle": self.cycle,
            "wake_reason": self.wake_reason,
            "previous_wakeup_cycle": self.previous_wakeup_cycle,
            "previous_wakeup_reason": self.previous_wakeup_reason,
            "game_time_seconds": self.game_time_seconds,
            "environment_delta": dict(self.environment_delta),
            "approved_task_ids": list(self.phase3_summary.get("approved_task_ids", [])),
            "rework_task_ids": list(self.phase3_summary.get("rework_task_ids", [])),
            "action_tools": list(self.execution_summary.get("action_tools", [])),
            "verification_status": self.verification_summary.get("status"),
            "verification_recommendation": self.verification_summary.get("recommendation"),
            "wakeup_suggested_cycle": self.wakeup_summary.get("suggested_wakeup_cycle"),
            "should_replan": bool(self.replan_summary.get("should_replan", False)),
            "replan_target_task_ids": list(self.replan_summary.get("target_task_ids", [])),
            "spawned_subagents": [dict(item) for item in self.spawned_subagents],
            "subagent_return_summaries": [dict(item) for item in self.subagent_return_summaries],
        }


class MainAgentDecisionJournal:
    """Per-instance full history + threshold-triggered layered compression context builder."""

    def __init__(
        self,
        policy: MainAgentContextCompressionPolicy | None = None,
        llm_service: Any | None = None,
    ) -> None:
        self._policy = policy or MainAgentContextCompressionPolicy()
        self._llm_service = llm_service
        self._records_by_instance: dict[str, list[MainAgentDecisionRecord]] = {}

    def configure(
        self,
        *,
        policy: MainAgentContextCompressionPolicy | None = None,
        llm_service: Any | None = None,
    ) -> None:
        if policy is not None:
            self._policy = policy
        if llm_service is not None:
            self._llm_service = llm_service

    def append(self, record: MainAgentDecisionRecord) -> None:
        key = str(record.instance_id)
        rows = self._records_by_instance.setdefault(key, [])
        rows.append(record)

    def latest(self, instance_id: str) -> MainAgentDecisionRecord | None:
        rows = self._records_by_instance.get(str(instance_id), [])
        if not rows:
            return None
        return rows[-1]

    def list_recent(self, instance_id: str, limit: int = 20) -> list[MainAgentDecisionRecord]:
        rows = self._records_by_instance.get(str(instance_id), [])
        if not rows:
            return []
        safe_limit = max(1, int(limit))
        return list(rows[-safe_limit:])

    def latest_summary(self, instance_id: str) -> dict[str, Any]:
        latest = self.latest(instance_id)
        if latest is None:
            return {
                "has_history": False,
                "cycle": None,
                "wake_reason": None,
                "game_time_seconds": None,
            }
        summary = latest.to_summary()
        summary["has_history"] = True
        return summary

    def clear(self, instance_id: str | None = None) -> None:
        if instance_id is None:
            self._records_by_instance.clear()
            return
        self._records_by_instance.pop(str(instance_id), None)

    async def build_runtime_context_async(self, instance_id: str) -> dict[str, Any]:
        rows = self._records_by_instance.get(str(instance_id), [])
        if not rows:
            return {
                "decision_history": {
                    "has_history": False,
                    "record_count": 0,
                    "latest": self.latest_summary(instance_id),
                    "compression": {
                        "applied": False,
                        "triggered": False,
                        "model": self._policy.model,
                        "context_budget_tokens": self._policy.context_budget_tokens,
                        "trigger_tokens": self._policy.trigger_tokens,
                        "estimated_tokens_before": 0,
                        "estimated_tokens_after": 0,
                        "within_budget": True,
                    },
                    "older_compressed_records": [],
                    "mid_compressed_records": [],
                    "recent_raw_records": [],
                }
            }

        summaries = [row.to_summary() for row in rows]
        token_before = _estimate_tokens({"records": summaries})
        triggered = token_before > self._policy.trigger_tokens

        if not triggered:
            return {
                "decision_history": {
                    "has_history": True,
                    "record_count": len(summaries),
                    "latest": dict(summaries[-1]),
                    "compression": {
                        "applied": False,
                        "triggered": False,
                        "model": self._policy.model,
                        "context_budget_tokens": self._policy.context_budget_tokens,
                        "trigger_tokens": self._policy.trigger_tokens,
                        "estimated_tokens_before": token_before,
                        "estimated_tokens_after": token_before,
                        "within_budget": token_before <= self._policy.context_budget_tokens,
                    },
                    "older_compressed_records": [],
                    "mid_compressed_records": [],
                    "recent_raw_records": summaries,
                }
            }

        old_segment, mid_segment, recent_segment = _split_segments(
            summaries,
            old_ratio=self._policy.old_segment_ratio,
            mid_ratio=self._policy.mid_segment_ratio,
        )
        if self._policy.parallel_compression:
            old_task = asyncio.create_task(
                self._compress_segment_async(old_segment, target_records=self._policy.old_target_records, label="older")
            )
            mid_task = asyncio.create_task(
                self._compress_segment_async(mid_segment, target_records=self._policy.mid_target_records, label="mid")
            )
            older_compressed, mid_compressed = await asyncio.gather(old_task, mid_task)
        else:
            older_compressed = await self._compress_segment_async(
                old_segment,
                target_records=self._policy.old_target_records,
                label="older",
            )
            mid_compressed = await self._compress_segment_async(
                mid_segment,
                target_records=self._policy.mid_target_records,
                label="mid",
            )

        payload = {
            "decision_history": {
                "has_history": True,
                "record_count": len(summaries),
                "latest": dict(summaries[-1]),
                "compression": {
                    "applied": True,
                    "triggered": True,
                    "model": self._policy.model,
                    "context_budget_tokens": self._policy.context_budget_tokens,
                    "trigger_tokens": self._policy.trigger_tokens,
                    "segment_ratios": {
                        "old": self._policy.old_segment_ratio,
                        "mid": self._policy.mid_segment_ratio,
                        "recent": self._policy.recent_segment_ratio,
                    },
                    "targets": {
                        "older_records": self._policy.old_target_records,
                        "mid_records": self._policy.mid_target_records,
                    },
                    "estimated_tokens_before": token_before,
                    "estimated_tokens_after": 0,
                    "within_budget": False,
                },
                "older_compressed_records": older_compressed,
                "mid_compressed_records": mid_compressed,
                "recent_raw_records": recent_segment,
            }
        }
        token_after = _estimate_tokens(payload)
        payload["decision_history"]["compression"]["estimated_tokens_after"] = token_after
        payload["decision_history"]["compression"]["within_budget"] = token_after <= self._policy.context_budget_tokens
        return payload

    def build_runtime_context(self, instance_id: str) -> dict[str, Any]:
        rows = self._records_by_instance.get(str(instance_id), [])
        latest = self.latest_summary(instance_id)
        recent = [row.to_summary() for row in rows[-5:]]
        return {
            "decision_history": {
                "has_history": bool(rows),
                "record_count": len(rows),
                "latest": latest,
                "recent": recent,
            }
        }

    async def _compress_segment_async(
        self,
        segment: Sequence[Mapping[str, Any]],
        *,
        target_records: int,
        label: str,
    ) -> list[dict[str, Any]]:
        if not segment:
            return []
        chunks = _chunk_records(segment, target_records=max(1, int(target_records)))
        if self._policy.parallel_compression:
            tasks = [
                asyncio.create_task(
                    self._summarize_chunk_async(
                        chunk=chunk,
                        label=label,
                        chunk_index=index,
                        chunk_total=len(chunks),
                    )
                )
                for index, chunk in enumerate(chunks)
            ]
            rows = await asyncio.gather(*tasks)
            return [dict(item) for item in rows]

        rows: list[dict[str, Any]] = []
        for index, chunk in enumerate(chunks):
            rows.append(
                await self._summarize_chunk_async(
                    chunk=chunk,
                    label=label,
                    chunk_index=index,
                    chunk_total=len(chunks),
                )
            )
        return rows

    async def _summarize_chunk_async(
        self,
        *,
        chunk: Sequence[Mapping[str, Any]],
        label: str,
        chunk_index: int,
        chunk_total: int,
    ) -> dict[str, Any]:
        fallback = _summarize_chunk_deterministic(
            chunk=chunk,
            label=label,
            chunk_index=chunk_index,
            chunk_total=chunk_total,
        )
        llm_service = self._llm_service
        if llm_service is None:
            return fallback
        if not hasattr(llm_service, "chat_json_async"):
            return fallback

        system_prompt = (
            "You summarize SC2 main-agent decision history. "
            "Return JSON only with fields: "
            "source_cycle_start,source_cycle_end,wake_reason_distribution,key_decisions,key_actions,key_outcomes,summary. "
            "Keep concise and factual."
        )
        user_payload = {
            "label": label,
            "chunk_index": chunk_index,
            "chunk_total": chunk_total,
            "records": [dict(item) for item in chunk],
        }
        try:
            raw = await llm_service.chat_json_async(
                system_prompt=system_prompt,
                user_payload=user_payload,
            )
        except Exception:
            return fallback
        if not isinstance(raw, Mapping):
            return fallback
        return _normalize_llm_summary(raw=raw, fallback=fallback)

    @staticmethod
    def compute_environment_delta(
        previous: Mapping[str, Any] | None,
        current: Mapping[str, Any] | None,
    ) -> dict[str, Any]:
        prev = dict(previous or {})
        cur = dict(current or {})
        delta: dict[str, Any] = {}
        keys = set(prev.keys()).union(cur.keys())
        for key in sorted(keys):
            prev_value = prev.get(key)
            cur_value = cur.get(key)
            if isinstance(prev_value, (int, float)) and isinstance(cur_value, (int, float)):
                diff = cur_value - prev_value
                if diff != 0:
                    delta[key] = diff
                continue
            if prev_value != cur_value:
                delta[key] = {"from": prev_value, "to": cur_value}
        return delta


def _coerce_positive_int(raw: Any, fallback: int) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return int(fallback)
    if value <= 0:
        return int(fallback)
    return value


def _coerce_ratio(raw: Any, *, fallback: float) -> float:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return float(fallback)
    if value <= 0:
        return float(fallback)
    return value


def _estimate_tokens(payload: Any) -> int:
    try:
        rendered = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    except Exception:
        rendered = str(payload)
    # Approximation for mixed CJK + ASCII prompt payload.
    return max(1, int(math.ceil(len(rendered) / 3)))


def _split_segments(
    summaries: Sequence[Mapping[str, Any]],
    *,
    old_ratio: float,
    mid_ratio: float,
) -> tuple[list[Mapping[str, Any]], list[Mapping[str, Any]], list[Mapping[str, Any]]]:
    total = len(summaries)
    if total <= 1:
        return list(summaries), [], []

    old_count = max(1, int(total * old_ratio))
    mid_count = max(1, int(total * mid_ratio))
    if old_count + mid_count >= total:
        mid_count = max(1, total - old_count - 1)
    if old_count + mid_count >= total:
        old_count = max(1, total - mid_count - 1)
    recent_count = max(1, total - old_count - mid_count)
    old_segment = list(summaries[:old_count])
    mid_segment = list(summaries[old_count : old_count + mid_count])
    recent_segment = list(summaries[-recent_count:])
    return old_segment, mid_segment, recent_segment


def _chunk_records(
    records: Sequence[Mapping[str, Any]],
    *,
    target_records: int,
) -> list[list[Mapping[str, Any]]]:
    if not records:
        return []
    target = max(1, int(target_records))
    chunk_size = max(1, int(math.ceil(len(records) / target)))
    chunks: list[list[Mapping[str, Any]]] = []
    for index in range(0, len(records), chunk_size):
        chunks.append(list(records[index : index + chunk_size]))
    return chunks


def _summarize_chunk_deterministic(
    *,
    chunk: Sequence[Mapping[str, Any]],
    label: str,
    chunk_index: int,
    chunk_total: int,
) -> dict[str, Any]:
    first = dict(chunk[0])
    last = dict(chunk[-1])
    source_cycle_start = _coerce_positive_int(first.get("cycle"), 1)
    source_cycle_end = _coerce_positive_int(last.get("cycle"), source_cycle_start)
    wake_reason_distribution: dict[str, int] = {}
    action_tools: set[str] = set()
    verification_distribution: dict[str, int] = {}
    approved_total = 0
    rework_total = 0
    replan_count = 0

    for row in chunk:
        wake = str(row.get("wake_reason", "unknown")).strip() or "unknown"
        wake_reason_distribution[wake] = wake_reason_distribution.get(wake, 0) + 1

        tools = row.get("action_tools", [])
        if isinstance(tools, list):
            action_tools.update(str(item) for item in tools if str(item).strip())

        approved = row.get("approved_task_ids", [])
        if isinstance(approved, list):
            approved_total += len(approved)
        rework = row.get("rework_task_ids", [])
        if isinstance(rework, list):
            rework_total += len(rework)

        status = str(row.get("verification_status", "unknown")).strip() or "unknown"
        verification_distribution[status] = verification_distribution.get(status, 0) + 1

        if bool(row.get("should_replan", False)):
            replan_count += 1

    key_decisions = [
        f"approved_total={approved_total}",
        f"rework_total={rework_total}",
        f"replan_count={replan_count}",
    ]
    key_actions = sorted(action_tools)[:8]
    key_outcomes = [f"{name}:{count}" for name, count in sorted(verification_distribution.items())]
    summary = (
        f"chunk={label}[{chunk_index + 1}/{chunk_total}] "
        f"cycles={source_cycle_start}-{source_cycle_end} "
        f"approved={approved_total} rework={rework_total} replan={replan_count}"
    )
    return {
        "chunk_label": label,
        "chunk_index": int(chunk_index),
        "chunk_total": int(chunk_total),
        "source_cycle_start": source_cycle_start,
        "source_cycle_end": source_cycle_end,
        "wake_reason_distribution": wake_reason_distribution,
        "key_decisions": key_decisions,
        "key_actions": key_actions,
        "key_outcomes": key_outcomes,
        "summary": summary,
    }


def _normalize_llm_summary(raw: Mapping[str, Any], fallback: Mapping[str, Any]) -> dict[str, Any]:
    output = dict(fallback)
    output["source_cycle_start"] = _coerce_positive_int(
        raw.get("source_cycle_start"),
        _coerce_positive_int(fallback.get("source_cycle_start"), 1),
    )
    output["source_cycle_end"] = _coerce_positive_int(
        raw.get("source_cycle_end"),
        _coerce_positive_int(fallback.get("source_cycle_end"), output["source_cycle_start"]),
    )

    wake_dist = raw.get("wake_reason_distribution", {})
    if isinstance(wake_dist, Mapping):
        output["wake_reason_distribution"] = {
            str(key): _coerce_positive_int(value, 0) for key, value in wake_dist.items() if str(key).strip()
        }

    for key in ("key_decisions", "key_actions", "key_outcomes"):
        value = raw.get(key)
        if isinstance(value, list):
            output[key] = [str(item) for item in value[:12]]

    summary = str(raw.get("summary", "")).strip()
    if summary:
        output["summary"] = summary
    return output

