from __future__ import annotations

from contextlib import contextmanager
from dataclasses import dataclass, field
from time import perf_counter
from typing import Any, Iterator, Mapping, Protocol


class SupportsObserveMs(Protocol):
    def observe_ms(
        self,
        name: str,
        value_ms: float,
        tags: Mapping[str, Any] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> Any:
        ...


@contextmanager
def timed_metric(
    service: SupportsObserveMs,
    name: str,
    tags: Mapping[str, Any] | None = None,
    fields: Mapping[str, Any] | None = None,
) -> Iterator[None]:
    started = perf_counter()
    try:
        yield
    finally:
        duration_ms = (perf_counter() - started) * 1000.0
        service.observe_ms(name=name, value_ms=duration_ms, tags=tags, fields=fields)


@dataclass
class MetricsScope:
    service: SupportsObserveMs
    base_tags: dict[str, Any] = field(default_factory=dict)
    base_fields: dict[str, Any] = field(default_factory=dict)

    def merge_tags(self, tags: Mapping[str, Any] | None = None) -> dict[str, Any]:
        merged = dict(self.base_tags)
        if tags:
            merged.update(dict(tags))
        return merged

    def merge_fields(self, fields: Mapping[str, Any] | None = None) -> dict[str, Any]:
        merged = dict(self.base_fields)
        if fields:
            merged.update(dict(fields))
        return merged

    @contextmanager
    def timed(
        self,
        name: str,
        tags: Mapping[str, Any] | None = None,
        fields: Mapping[str, Any] | None = None,
    ) -> Iterator[None]:
        with timed_metric(
            service=self.service,
            name=name,
            tags=self.merge_tags(tags),
            fields=self.merge_fields(fields),
        ):
            yield
