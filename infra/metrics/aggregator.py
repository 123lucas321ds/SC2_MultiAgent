from __future__ import annotations

from collections import defaultdict
from typing import Any

from .schemas import (
    METRIC_KIND_COUNTER,
    METRIC_KIND_EVENT,
    METRIC_KIND_GAUGE,
    METRIC_KIND_HISTOGRAM,
    MetricRecord,
)


class MetricsAggregator:
    """In-process metrics aggregator for quick summaries and validation."""

    def __init__(self) -> None:
        self._counter_totals: dict[str, float] = defaultdict(float)
        self._gauge_latest: dict[str, float] = {}
        self._histogram_values: dict[str, list[float]] = defaultdict(list)
        self._event_counts: dict[str, int] = defaultdict(int)
        self._total_records = 0

    @property
    def total_records(self) -> int:
        return self._total_records

    def consume(self, record: MetricRecord) -> None:
        self._total_records += 1
        if record.kind == METRIC_KIND_COUNTER:
            self._counter_totals[record.name] += float(record.value)
            return
        if record.kind == METRIC_KIND_GAUGE:
            self._gauge_latest[record.name] = float(record.value)
            return
        if record.kind == METRIC_KIND_HISTOGRAM:
            self._histogram_values[record.name].append(float(record.value))
            return
        if record.kind == METRIC_KIND_EVENT:
            self._event_counts[record.name] += 1
            return

    def summary(self) -> dict[str, Any]:
        histograms: dict[str, Any] = {}
        for name, values in self._histogram_values.items():
            histograms[name] = _summarize_values(values)
        return {
            "total_records": self._total_records,
            "counters": dict(self._counter_totals),
            "gauges": dict(self._gauge_latest),
            "histograms": histograms,
            "events": dict(self._event_counts),
        }


def _summarize_values(values: list[float]) -> dict[str, Any]:
    if not values:
        return {
            "count": 0,
            "min": 0.0,
            "max": 0.0,
            "avg": 0.0,
            "p50": 0.0,
            "p95": 0.0,
        }
    sorted_values = sorted(values)
    total = sum(sorted_values)
    count = len(sorted_values)
    return {
        "count": count,
        "min": sorted_values[0],
        "max": sorted_values[-1],
        "avg": total / count,
        "p50": _percentile(sorted_values, 50),
        "p95": _percentile(sorted_values, 95),
    }


def _percentile(sorted_values: list[float], percentile: int) -> float:
    if not sorted_values:
        return 0.0
    if percentile <= 0:
        return sorted_values[0]
    if percentile >= 100:
        return sorted_values[-1]
    index = (len(sorted_values) - 1) * (percentile / 100.0)
    low = int(index)
    high = min(low + 1, len(sorted_values) - 1)
    weight = index - low
    return sorted_values[low] * (1.0 - weight) + sorted_values[high] * weight
