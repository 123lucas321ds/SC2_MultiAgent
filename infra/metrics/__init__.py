"""Metrics infrastructure layer with JSON-driven configuration."""

from .aggregator import MetricsAggregator
from .config import MetricsConfig, SamplingConfig, SinkConfig, load_metrics_config
from .context import MetricsScope, timed_metric
from .metrics_service import MetricsService, build_sinks_from_config
from .reporter import MetricsReporter
from .schemas import MetricRecord
from .sinks import JsonlSink, MemorySink, NoopSink

__all__ = [
    "JsonlSink",
    "MemorySink",
    "MetricRecord",
    "MetricsAggregator",
    "MetricsConfig",
    "MetricsReporter",
    "MetricsScope",
    "MetricsService",
    "NoopSink",
    "SamplingConfig",
    "SinkConfig",
    "build_sinks_from_config",
    "load_metrics_config",
    "timed_metric",
]
