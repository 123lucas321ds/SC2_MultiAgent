from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Mapping


@dataclass(frozen=True)
class SkillFlowSpec:
    skill_name: str
    version: str
    description: str
    task_types: tuple[str, ...]
    recommended_steps: tuple[str, ...]
    validation_rules: tuple[str, ...]
    termination_conditions: tuple[str, ...]
    output_schema: Mapping[str, Any] = field(default_factory=dict)

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SkillFlowSpec":
        skill_name = _require_str_alias(data, ("skill_name", "name"))
        version = _require_optional_str(data.get("version"), default="0.1.0")
        description = _require_optional_str(data.get("description"), default="")
        task_types = tuple(_require_str_list(data.get("task_types", []), "task_types"))
        recommended_steps = tuple(_require_str_list(data.get("recommended_steps", []), "recommended_steps"))
        validation_rules = tuple(_require_str_list(data.get("validation_rules", []), "validation_rules"))
        termination_conditions = tuple(
            _require_str_list(data.get("termination_conditions", []), "termination_conditions")
        )
        output_schema = _require_mapping(data.get("output_schema", {}), "output_schema")
        return cls(
            skill_name=skill_name,
            version=version,
            description=description,
            task_types=task_types,
            recommended_steps=recommended_steps,
            validation_rules=validation_rules,
            termination_conditions=termination_conditions,
            output_schema=output_schema,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "skill_name": self.skill_name,
            "version": self.version,
            "description": self.description,
            "task_types": list(self.task_types),
            "recommended_steps": list(self.recommended_steps),
            "validation_rules": list(self.validation_rules),
            "termination_conditions": list(self.termination_conditions),
            "output_schema": dict(self.output_schema),
        }


@dataclass(frozen=True)
class SkillToolListSpec:
    skill_name: str
    version: str
    description: str
    allowlist: tuple[str, ...]
    optional_tools: tuple[str, ...] = field(default_factory=tuple)
    denied_tools: tuple[str, ...] = field(default_factory=tuple)
    notes: str | None = None

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "SkillToolListSpec":
        skill_name = _require_str_alias(data, ("skill_name", "name"))
        version = _require_optional_str(data.get("version"), default="0.1.0")
        description = _require_optional_str(data.get("description"), default="")
        allowlist = tuple(_require_str_list(data.get("allowlist", []), "allowlist"))
        optional_tools = tuple(_require_str_list(data.get("optional_tools", []), "optional_tools"))
        denied_tools = tuple(_require_str_list(data.get("denied_tools", []), "denied_tools"))
        notes = data.get("notes")
        if notes is not None and not isinstance(notes, str):
            raise TypeError("notes must be a string when provided")
        return cls(
            skill_name=skill_name,
            version=version,
            description=description,
            allowlist=allowlist,
            optional_tools=optional_tools,
            denied_tools=denied_tools,
            notes=notes,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "skill_name": self.skill_name,
            "version": self.version,
            "description": self.description,
            "allowlist": list(self.allowlist),
            "optional_tools": list(self.optional_tools),
            "denied_tools": list(self.denied_tools),
        }
        if self.notes:
            payload["notes"] = self.notes
        return payload


@dataclass(frozen=True)
class SkillSpec:
    skill_name: str
    flow: SkillFlowSpec
    tool_list: SkillToolListSpec

    @property
    def allowlist(self) -> set[str]:
        return set(self.tool_list.allowlist)


def _require_str(data: Mapping[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise TypeError(f"{key} must be a non-empty string")
    return value


def _require_str_alias(data: Mapping[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    keys_text = "/".join(keys)
    raise TypeError(f"{keys_text} must be a non-empty string")


def _require_optional_str(raw: Any, *, default: str) -> str:
    if raw is None:
        return default
    if not isinstance(raw, str):
        raise TypeError("expected string value")
    value = raw.strip()
    if not value:
        return default
    return value


def _require_mapping(value: Any, key: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{key} must be a mapping")
    return value


def _require_str_list(value: Any, key: str) -> list[str]:
    if isinstance(value, tuple):
        value = list(value)
    if not isinstance(value, list):
        raise TypeError(f"{key} must be a list of strings")
    parsed: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise TypeError(f"{key} must be a list of strings")
        parsed.append(item)
    return parsed
