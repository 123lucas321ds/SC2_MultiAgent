from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any


METRIC_KIND_COUNTER = "counter"
METRIC_KIND_GAUGE = "gauge"
METRIC_KIND_HISTOGRAM = "histogram"
METRIC_KIND_EVENT = "event"
VALID_METRIC_KINDS = {
    METRIC_KIND_COUNTER,
    METRIC_KIND_GAUGE,
    METRIC_KIND_HISTOGRAM,
    METRIC_KIND_EVENT,
}


@dataclass(frozen=True)
class MetricRecord:
    name: str
    kind: str
    value: float
    timestamp: str
    tags: dict[str, str]
    fields: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "kind": self.kind,
            "value": self.value,
            "timestamp": self.timestamp,
            "tags": dict(self.tags),
            "fields": dict(self.fields),
        }


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
