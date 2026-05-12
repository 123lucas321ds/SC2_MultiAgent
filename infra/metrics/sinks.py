from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Protocol

from .schemas import MetricRecord


class MetricSink(Protocol):
    def emit(self, record: MetricRecord) -> None:
        ...

    def flush(self) -> None:
        ...

    def close(self) -> None:
        ...

    def healthcheck(self) -> dict[str, Any]:
        ...


class NoopSink:
    def __init__(self) -> None:
        self._emitted = 0

    def emit(self, record: MetricRecord) -> None:
        self._emitted += 1

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def healthcheck(self) -> dict[str, Any]:
        return {
            "type": "noop",
            "ok": True,
            "emitted": self._emitted,
        }


class MemorySink:
    def __init__(self) -> None:
        self._records: list[MetricRecord] = []

    @property
    def records(self) -> tuple[MetricRecord, ...]:
        return tuple(self._records)

    def emit(self, record: MetricRecord) -> None:
        self._records.append(record)

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def healthcheck(self) -> dict[str, Any]:
        return {
            "type": "memory",
            "ok": True,
            "emitted": len(self._records),
        }


class JsonlSink:
    def __init__(self, path: str | Path) -> None:
        target = Path(path)
        if not target.is_absolute():
            target = Path.cwd() / target
        self.path = target
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._emitted = 0

    def emit(self, record: MetricRecord) -> None:
        payload = record.to_dict()
        with self.path.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self._emitted += 1

    def flush(self) -> None:
        return None

    def close(self) -> None:
        return None

    def healthcheck(self) -> dict[str, Any]:
        return {
            "type": "jsonl",
            "ok": True,
            "path": str(self.path),
            "emitted": self._emitted,
        }
