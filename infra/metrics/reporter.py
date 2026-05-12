from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any, Mapping

from .aggregator import MetricsAggregator


class MetricsReporter:
    """Build human-readable and machine-readable summaries from aggregator data."""

    def __init__(self, aggregator: MetricsAggregator) -> None:
        self.aggregator = aggregator

    def build_report(self, extra_fields: Mapping[str, Any] | None = None) -> dict[str, Any]:
        report = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "summary": self.aggregator.summary(),
        }
        if extra_fields:
            report.update(dict(extra_fields))
        return report

    def render_json(self, extra_fields: Mapping[str, Any] | None = None) -> str:
        return json.dumps(self.build_report(extra_fields=extra_fields), ensure_ascii=False, indent=2)
