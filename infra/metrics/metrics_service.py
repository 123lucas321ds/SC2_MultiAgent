from __future__ import annotations

import json
from contextlib import contextmanager
from pathlib import Path
import sys
from time import sleep
from typing import Any, Iterator, Mapping

try:
    from .aggregator import MetricsAggregator
    from .config import MetricsConfig, load_metrics_config
    from .context import timed_metric
    from .reporter import MetricsReporter
    from .schemas import (
        METRIC_KIND_COUNTER,
        METRIC_KIND_EVENT,
        METRIC_KIND_GAUGE,
        METRIC_KIND_HISTOGRAM,
        MetricRecord,
        VALID_METRIC_KINDS,
        utc_now_iso,
    )
    from .sinks import JsonlSink, MemorySink, MetricSink, NoopSink
except ImportError:
    repo_root = Path(__file__).resolve().parents[2]
    if str(repo_root) not in sys.path:
        sys.path.insert(0, str(repo_root))
    from infra.metrics.aggregator import MetricsAggregator
    from infra.metrics.config import MetricsConfig, load_metrics_config
    from infra.metrics.context import timed_metric
    from infra.metrics.reporter import MetricsReporter
    from infra.metrics.schemas import (
        METRIC_KIND_COUNTER,
        METRIC_KIND_EVENT,
        METRIC_KIND_GAUGE,
        METRIC_KIND_HISTOGRAM,
        MetricRecord,
        VALID_METRIC_KINDS,
        utc_now_iso,
    )
    from infra.metrics.sinks import JsonlSink, MemorySink, MetricSink, NoopSink


class MetricsService:
    """Metrics collection service with configurable sinks and in-process summary."""

    def __init__(
        self,
        config: MetricsConfig,
        sinks: list[MetricSink] | None = None,
        aggregator: MetricsAggregator | None = None,
    ) -> None:
        self.config = config
        self._sinks = list(sinks) if sinks is not None else build_sinks_from_config(config)
        self._aggregator = aggregator if aggregator is not None else MetricsAggregator()
        self._emitted_count = 0

    @classmethod
    def from_json(cls, config_path: str | Path | None = None) -> "MetricsService":
        return cls(config=load_metrics_config(config_path))

    @property
    def emitted_count(self) -> int:
        return self._emitted_count

    def inc(
        self,
        name: str,
        value: float = 1.0,
        tags: Mapping[str, Any] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> MetricRecord | None:
        return self._emit(METRIC_KIND_COUNTER, name=name, value=float(value), tags=tags, fields=fields)

    def set_gauge(
        self,
        name: str,
        value: float,
        tags: Mapping[str, Any] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> MetricRecord | None:
        return self._emit(METRIC_KIND_GAUGE, name=name, value=float(value), tags=tags, fields=fields)

    def observe_ms(
        self,
        name: str,
        value_ms: float,
        tags: Mapping[str, Any] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> MetricRecord | None:
        return self._emit(METRIC_KIND_HISTOGRAM, name=name, value=float(value_ms), tags=tags, fields=fields)

    def event(
        self,
        name: str,
        tags: Mapping[str, Any] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> MetricRecord | None:
        return self._emit(METRIC_KIND_EVENT, name=name, value=1.0, tags=tags, fields=fields)

    @contextmanager
    def timed(
        self,
        name: str,
        tags: Mapping[str, Any] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> Iterator[None]:
        with timed_metric(service=self, name=name, tags=tags, fields=fields):
            yield

    def summary(self) -> dict[str, Any]:
        return self._aggregator.summary()

    def healthcheck(self) -> dict[str, Any]:
        return {
            "ok": True,
            "enabled": self.config.enabled,
            "service": self.config.service,
            "flush_interval_sec": self.config.flush_interval_sec,
            "emitted_count": self._emitted_count,
            "sink_count": len(self._sinks),
            "sinks": [sink.healthcheck() for sink in self._sinks],
        }

    def flush(self) -> None:
        for sink in self._sinks:
            sink.flush()

    def close(self) -> None:
        for sink in self._sinks:
            sink.close()

    def get_memory_records(self) -> tuple[MetricRecord, ...]:
        records: list[MetricRecord] = []
        for sink in self._sinks:
            if isinstance(sink, MemorySink):
                records.extend(sink.records)
        return tuple(records)

    def build_report(self, extra_fields: Mapping[str, Any] | None = None) -> str:
        reporter = MetricsReporter(self._aggregator)
        return reporter.render_json(extra_fields=extra_fields)

    def _emit(
        self,
        kind: str,
        *,
        name: str,
        value: float,
        tags: Mapping[str, Any] | None,
        fields: Mapping[str, Any] | None,
    ) -> MetricRecord | None:
        if kind not in VALID_METRIC_KINDS:
            raise ValueError(f"unsupported metric kind: {kind}")
        metric_name = _require_non_empty_string(name, "name")
        if not self.config.enabled:
            return None

        normalized_tags, normalized_fields = self._normalize_tags_and_fields(tags=tags, fields=fields)
        record = MetricRecord(
            name=metric_name,
            kind=kind,
            value=float(value),
            timestamp=utc_now_iso(),
            tags=normalized_tags,
            fields=normalized_fields,
        )
        for sink in self._sinks:
            sink.emit(record)
        self._aggregator.consume(record)
        self._emitted_count += 1
        return record

    def _normalize_tags_and_fields(
        self,
        *,
        tags: Mapping[str, Any] | None,
        fields: Mapping[str, Any] | None,
    ) -> tuple[dict[str, str], dict[str, Any]]:
        normalized_tags: dict[str, str] = dict(self.config.default_tags)
        raw_fields: dict[str, Any] = dict(fields or {})
        high_cardinality_keys = set(self.config.high_cardinality_tag_keys)

        for raw_key, raw_value in dict(tags or {}).items():
            key = str(raw_key).strip()
            if not key:
                continue
            if key in high_cardinality_keys:
                raw_fields[key] = raw_value
                continue
            normalized_tags[key] = str(raw_value)
        return normalized_tags, raw_fields


def build_sinks_from_config(config: MetricsConfig) -> list[MetricSink]:
    sinks: list[MetricSink] = []
    for sink_config in config.sinks:
        if not sink_config.enabled:
            continue
        if sink_config.type == "jsonl":
            sink_path = sink_config.path or "runtime_state/metrics/metrics.jsonl"
            sinks.append(JsonlSink(sink_path))
            continue
        if sink_config.type == "memory":
            sinks.append(MemorySink())
            continue
        if sink_config.type == "noop":
            sinks.append(NoopSink())
            continue
    if not sinks:
        sinks.append(NoopSink())
    return sinks


def _require_non_empty_string(raw: Any, field_name: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return raw.strip()


def _run_self_test() -> int:
    report: dict[str, Any]
    try:
        service = MetricsService.from_json()
        service.inc("tool.call.total", tags={"instance_id": "selftest", "task_id": "t-001"})
        service.observe_ms("tool.call.duration_ms", value_ms=12.5, tags={"instance_id": "selftest"})
        service.set_gauge("runtime.pending_tasks", value=3, tags={"instance_id": "selftest"})
        with service.timed("runtime.cycle.duration_ms", tags={"trace_id": "trace-001"}):
            sleep(0.001)
        service.event("runtime.validation.ok", tags={"instance_id": "selftest"}, fields={"message": "self-test"})
        service.flush()

        summary = service.summary()
        health = service.healthcheck()
        report = {
            "ok": health["ok"] and health["emitted_count"] >= 5,
            "module": "infra.metrics.metrics_service",
            "emitted_count": health["emitted_count"],
            "sink_count": health["sink_count"],
            "summary": summary,
        }
        service.close()
    except Exception as exc:
        report = {
            "ok": False,
            "module": "infra.metrics.metrics_service",
            "error": f"{type(exc).__name__}: {exc}",
        }
        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 1

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0 if report.get("ok") else 1


if __name__ == "__main__":
    raise SystemExit(_run_self_test())
