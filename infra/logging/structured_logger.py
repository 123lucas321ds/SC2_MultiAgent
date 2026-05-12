from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
import sys
from threading import RLock
from typing import Any, Mapping, Protocol

_LEVEL_ORDER = {
    "DEBUG": 10,
    "INFO": 20,
    "WARNING": 30,
    "ERROR": 40,
    "CRITICAL": 50,
}


class LogSink(Protocol):
    def emit(self, line: str, record: Mapping[str, Any]) -> None:
        ...

    def close(self) -> None:
        ...

    def healthcheck(self) -> dict[str, Any]:
        ...


@dataclass(frozen=True)
class LoggingSinkConfig:
    type: str = "jsonl"
    enabled: bool = True
    path: str | None = None
    stream: str = "stdout"

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "LoggingSinkConfig":
        sink_type = str(payload.get("type", "jsonl")).strip().lower()
        if sink_type not in {"jsonl", "console", "noop"}:
            raise ValueError("logging sink type must be one of: jsonl, console, noop")
        stream = str(payload.get("stream", "stdout")).strip().lower()
        if stream not in {"stdout", "stderr"}:
            raise ValueError("logging sink stream must be one of: stdout, stderr")
        raw_path = payload.get("path")
        path = str(raw_path).strip() if isinstance(raw_path, str) and raw_path.strip() else None
        return cls(
            type=sink_type,
            enabled=bool(payload.get("enabled", True)),
            path=path,
            stream=stream,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "enabled": self.enabled,
            "path": self.path,
            "stream": self.stream,
        }


@dataclass(frozen=True)
class LoggingConfig:
    level: str = "INFO"
    format: str = "json"
    include_timestamp: bool = True
    include_logger_name: bool = True
    default_fields: dict[str, Any] = field(default_factory=dict)
    sinks: tuple[LoggingSinkConfig, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "LoggingConfig":
        level = str(payload.get("level", "INFO")).strip().upper()
        if level not in _LEVEL_ORDER:
            raise ValueError("level must be one of: DEBUG, INFO, WARNING, ERROR, CRITICAL")
        text_format = str(payload.get("format", "json")).strip().lower()
        if text_format not in {"json", "plain"}:
            raise ValueError("format must be one of: json, plain")
        raw_default_fields = payload.get("default_fields", {})
        if not isinstance(raw_default_fields, Mapping):
            raise TypeError("default_fields must be a mapping")
        raw_sinks = payload.get("sinks")
        if raw_sinks is None:
            sinks = (LoggingSinkConfig(type="jsonl", enabled=True, path="runtime_state/logs/runtime.log.jsonl"),)
        elif isinstance(raw_sinks, list):
            sinks = tuple(LoggingSinkConfig.from_dict(item) for item in raw_sinks if isinstance(item, Mapping))
        else:
            raise TypeError("sinks must be a list when provided")
        return cls(
            level=level,
            format=text_format,
            include_timestamp=bool(payload.get("include_timestamp", True)),
            include_logger_name=bool(payload.get("include_logger_name", True)),
            default_fields=dict(raw_default_fields),
            sinks=sinks,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "level": self.level,
            "format": self.format,
            "include_timestamp": self.include_timestamp,
            "include_logger_name": self.include_logger_name,
            "default_fields": dict(self.default_fields),
            "sinks": [sink.to_dict() for sink in self.sinks],
        }


class StructuredLogger:
    """Structured logger wrapper backed by JSON config."""

    def __init__(self, name: str, config: LoggingConfig, sinks: list[LogSink] | None = None) -> None:
        if not name.strip():
            raise ValueError("logger name must be non-empty")
        self.name = name.strip()
        self.config = config
        self._sinks = list(sinks) if sinks is not None else build_sinks_from_config(config)
        self._min_level_value = _LEVEL_ORDER.get(self.config.level, _LEVEL_ORDER["INFO"])

    @classmethod
    def from_json(cls, name: str, config_path: str | Path | None = None) -> "StructuredLogger":
        return cls(name=name, config=load_logging_config(config_path))

    def format_record(
        self,
        level: str,
        message: str,
        fields: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not message.strip():
            raise ValueError("message must be non-empty")
        record: dict[str, Any] = {
            "level": level.strip().upper(),
            "message": message.strip(),
        }
        if self.config.include_timestamp:
            record["timestamp"] = datetime.now(timezone.utc).isoformat()
        if self.config.include_logger_name:
            record["logger"] = self.name
        record.update(self.config.default_fields)
        if fields:
            record.update(dict(fields))
        return record

    def emit(
        self,
        level: str,
        message: str,
        fields: Mapping[str, Any] | None = None,
    ) -> str:
        normalized_level = str(level).strip().upper()
        record = self.format_record(level=normalized_level, message=message, fields=fields)
        if self.config.format == "json":
            line = json.dumps(record, ensure_ascii=False, sort_keys=True)
        else:
            line = _to_plain_line(record)
        if self._should_emit(normalized_level):
            self._write_sinks(line=line, record=record)
        return line

    def info(self, message: str, fields: Mapping[str, Any] | None = None) -> str:
        return self.emit(level="INFO", message=message, fields=fields)

    def warning(self, message: str, fields: Mapping[str, Any] | None = None) -> str:
        return self.emit(level="WARNING", message=message, fields=fields)

    def error(self, message: str, fields: Mapping[str, Any] | None = None) -> str:
        return self.emit(level="ERROR", message=message, fields=fields)

    def debug(self, message: str, fields: Mapping[str, Any] | None = None) -> str:
        return self.emit(level="DEBUG", message=message, fields=fields)

    def close(self) -> None:
        for sink in self._sinks:
            sink.close()

    def healthcheck(self) -> dict[str, Any]:
        return {
            "ok": True,
            "logger": self.name,
            "level": self.config.level,
            "format": self.config.format,
            "sink_count": len(self._sinks),
            "sinks": [sink.healthcheck() for sink in self._sinks],
        }

    def _should_emit(self, level: str) -> bool:
        value = _LEVEL_ORDER.get(level, _LEVEL_ORDER["INFO"])
        return value >= self._min_level_value

    def _write_sinks(self, *, line: str, record: Mapping[str, Any]) -> None:
        for sink in self._sinks:
            sink.emit(line=line, record=record)


def load_logging_config(config_path: str | Path | None = None) -> LoggingConfig:
    path = Path(config_path) if config_path is not None else Path(__file__).resolve().parent / "config.json"
    payload = _load_json_object(path)
    return LoggingConfig.from_dict(payload)


def _load_json_object(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise TypeError(f"json root must be object: {path}")
    return payload


def _to_plain_line(record: Mapping[str, Any]) -> str:
    parts = [f"{key}={record[key]}" for key in sorted(record.keys())]
    return " ".join(parts)


class NoopLogSink:
    def __init__(self) -> None:
        self._emitted = 0

    def emit(self, line: str, record: Mapping[str, Any]) -> None:
        self._emitted += 1

    def close(self) -> None:
        return None

    def healthcheck(self) -> dict[str, Any]:
        return {"type": "noop", "ok": True, "emitted": self._emitted}


class ConsoleLogSink:
    def __init__(self, stream: str = "stdout") -> None:
        self._stream_name = stream if stream in {"stdout", "stderr"} else "stdout"
        self._stream = sys.stdout if self._stream_name == "stdout" else sys.stderr
        self._lock = RLock()
        self._emitted = 0

    def emit(self, line: str, record: Mapping[str, Any]) -> None:
        with self._lock:
            self._stream.write(line + "\n")
            self._stream.flush()
            self._emitted += 1

    def close(self) -> None:
        return None

    def healthcheck(self) -> dict[str, Any]:
        return {
            "type": "console",
            "ok": True,
            "stream": self._stream_name,
            "emitted": self._emitted,
        }


class JsonlLogSink:
    def __init__(self, path: str | Path) -> None:
        target = Path(path)
        if not target.is_absolute():
            target = Path.cwd() / target
        self.path = target
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = RLock()
        self._emitted = 0

    def emit(self, line: str, record: Mapping[str, Any]) -> None:
        with self._lock:
            with self.path.open("a", encoding="utf-8") as stream:
                stream.write(line + "\n")
            self._emitted += 1

    def close(self) -> None:
        return None

    def healthcheck(self) -> dict[str, Any]:
        return {
            "type": "jsonl",
            "ok": True,
            "path": str(self.path),
            "emitted": self._emitted,
        }


def build_sinks_from_config(config: LoggingConfig) -> list[LogSink]:
    sinks: list[LogSink] = []
    for sink_config in config.sinks:
        if not sink_config.enabled:
            continue
        if sink_config.type == "jsonl":
            sink_path = sink_config.path or "runtime_state/logs/runtime.log.jsonl"
            sinks.append(JsonlLogSink(sink_path))
            continue
        if sink_config.type == "console":
            sinks.append(ConsoleLogSink(stream=sink_config.stream))
            continue
        if sink_config.type == "noop":
            sinks.append(NoopLogSink())
            continue
    if not sinks:
        sinks.append(NoopLogSink())
    return sinks
