from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class SamplingConfig:
    default_rate: float = 1.0

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "SamplingConfig":
        value = float(payload.get("default_rate", 1.0))
        if not 0.0 <= value <= 1.0:
            raise ValueError("sampling.default_rate must be in [0.0, 1.0]")
        return cls(default_rate=value)

    def to_dict(self) -> dict[str, Any]:
        return {
            "default_rate": self.default_rate,
        }


@dataclass(frozen=True)
class SinkConfig:
    type: str
    path: str = ""
    enabled: bool = True

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "SinkConfig":
        sink_type = _require_non_empty_string(payload.get("type"), "sinks[].type").lower()
        if sink_type not in {"jsonl", "memory", "noop"}:
            raise ValueError("sinks[].type must be one of: jsonl, memory, noop")
        path = str(payload.get("path", "")).strip()
        return cls(
            type=sink_type,
            path=path,
            enabled=bool(payload.get("enabled", True)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "type": self.type,
            "path": self.path,
            "enabled": self.enabled,
        }


@dataclass(frozen=True)
class MetricsConfig:
    enabled: bool = True
    service: str = "SC2_02"
    flush_interval_sec: int = 10
    default_tags: dict[str, str] = field(default_factory=dict)
    high_cardinality_tag_keys: tuple[str, ...] = ()
    sampling: SamplingConfig = SamplingConfig()
    sinks: tuple[SinkConfig, ...] = ()

    @classmethod
    def from_dict(cls, payload: Mapping[str, Any]) -> "MetricsConfig":
        service = _require_non_empty_string(payload.get("service", "SC2_02"), "service")
        raw_default_tags = payload.get("default_tags", {})
        if not isinstance(raw_default_tags, Mapping):
            raise TypeError("default_tags must be a mapping")
        default_tags = {str(key): str(value) for key, value in raw_default_tags.items()}

        raw_high_cardinality = payload.get("high_cardinality_tag_keys", [])
        if not isinstance(raw_high_cardinality, Sequence) or isinstance(raw_high_cardinality, (str, bytes)):
            raise TypeError("high_cardinality_tag_keys must be a sequence")
        high_cardinality_tag_keys = tuple(str(key).strip() for key in raw_high_cardinality if str(key).strip())

        raw_sampling = payload.get("sampling", {})
        if not isinstance(raw_sampling, Mapping):
            raise TypeError("sampling must be a mapping")

        raw_sinks = payload.get("sinks", [])
        if not isinstance(raw_sinks, list):
            raise TypeError("sinks must be a list")
        sinks = tuple(
            SinkConfig.from_dict(item)
            for item in raw_sinks
            if isinstance(item, Mapping)
        )

        flush_interval_sec = _coerce_positive_int(payload.get("flush_interval_sec", 10), "flush_interval_sec")
        return cls(
            enabled=bool(payload.get("enabled", True)),
            service=service,
            flush_interval_sec=flush_interval_sec,
            default_tags=default_tags,
            high_cardinality_tag_keys=high_cardinality_tag_keys,
            sampling=SamplingConfig.from_dict(raw_sampling),
            sinks=sinks,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "service": self.service,
            "flush_interval_sec": self.flush_interval_sec,
            "default_tags": dict(self.default_tags),
            "high_cardinality_tag_keys": list(self.high_cardinality_tag_keys),
            "sampling": self.sampling.to_dict(),
            "sinks": [sink.to_dict() for sink in self.sinks],
        }


def load_metrics_config(config_path: str | Path | None = None) -> MetricsConfig:
    path = Path(config_path) if config_path is not None else Path(__file__).resolve().parent / "config.json"
    payload = _load_json_object(path)
    return MetricsConfig.from_dict(payload)


def _load_json_object(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise TypeError(f"json root must be object: {path}")
    return payload


def _require_non_empty_string(raw: Any, field_name: str) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"{field_name} must be a non-empty string")
    return raw.strip()


def _coerce_positive_int(raw: Any, field_name: str) -> int:
    try:
        value = int(raw)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{field_name} must be a positive integer") from exc
    if value <= 0:
        raise ValueError(f"{field_name} must be a positive integer")
    return value
