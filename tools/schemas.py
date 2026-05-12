from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Mapping


class _StringEnum(str, Enum):
    @classmethod
    def parse(cls, value: str, field_name: str) -> "_StringEnum":
        try:
            return cls(value)
        except ValueError as exc:
            choices = ", ".join(item.value for item in cls)
            raise ValueError(f"{field_name} must be one of: {choices}. got={value!r}") from exc


class ToolSource(_StringEnum):
    LEGACY = "legacy"
    BOT_AI = "bot_ai"
    UNIT_UNITS = "unit_units"


class ToolCategory(_StringEnum):
    GAME_BASIC_QUERY = "game_basic_query"
    UNIT_INFO_QUERY = "unit_info_query"
    STATIC_KNOWLEDGE_QUERY = "static_knowledge_query"
    PRIMITIVE_ACTION = "primitive_action"
    COMPOSITE_ACTION = "composite_action"
    VERIFICATION = "verification"

    @classmethod
    def parse(cls, value: str, field_name: str) -> "ToolCategory":
        alias_map = {
            "read": cls.GAME_BASIC_QUERY.value,
            "knowledge": cls.STATIC_KNOWLEDGE_QUERY.value,
            "primitive_act": cls.PRIMITIVE_ACTION.value,
            "composite_act": cls.COMPOSITE_ACTION.value,
            "verify": cls.VERIFICATION.value,
        }
        normalized = alias_map.get(value, value)
        return super().parse(normalized, field_name)  # type: ignore[misc]


class ToolScope(_StringEnum):
    INSTANCE = "instance"
    SHARED = "shared"


class ToolRiskLevel(_StringEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"
    CRITICAL = "critical"


class ToolExecutionMode(_StringEnum):
    SYNC = "sync"
    ASYNC = "async"
    THREAD_BRIDGE = "thread_bridge"


class ToolConcurrencyGroup(_StringEnum):
    QUERY = "query"
    VERIFY = "verify"
    ACTION = "action"
    KNOWLEDGE = "knowledge"

    @classmethod
    def parse(cls, value: str, field_name: str) -> "ToolConcurrencyGroup":
        alias_map = {
            "read": cls.QUERY.value,
            "verification": cls.VERIFY.value,
            "primitive_action": cls.ACTION.value,
            "composite_action": cls.ACTION.value,
            "static_knowledge_query": cls.KNOWLEDGE.value,
        }
        normalized = alias_map.get(value, value)
        return super().parse(normalized, field_name)  # type: ignore[misc]


@dataclass(frozen=True)
class ToolRetryPolicy:
    max_retries: int = 0
    backoff_ms: int = 0
    retry_on: tuple[str, ...] = field(default_factory=tuple)

    @classmethod
    def from_dict(
        cls,
        value: Mapping[str, Any],
        *,
        fallback: "ToolRetryPolicy | None" = None,
    ) -> "ToolRetryPolicy":
        base = fallback or cls()
        max_retries = _require_non_negative_int(value.get("max_retries", base.max_retries), "retry_policy.max_retries")
        backoff_ms = _require_non_negative_int(value.get("backoff_ms", base.backoff_ms), "retry_policy.backoff_ms")
        retry_on = tuple(_require_str_list(value.get("retry_on", list(base.retry_on)), "retry_policy.retry_on"))
        return cls(
            max_retries=max_retries,
            backoff_ms=backoff_ms,
            retry_on=retry_on,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "max_retries": self.max_retries,
            "backoff_ms": self.backoff_ms,
            "retry_on": list(self.retry_on),
        }


@dataclass(frozen=True)
class ToolExecutionContract:
    execution_mode: ToolExecutionMode
    concurrency_group: ToolConcurrencyGroup
    timeout_ms: int
    retry_policy: ToolRetryPolicy = field(default_factory=ToolRetryPolicy)
    idempotent: bool = False

    @classmethod
    def defaults_for_category(cls, category: ToolCategory) -> "ToolExecutionContract":
        if category == ToolCategory.STATIC_KNOWLEDGE_QUERY:
            return cls(
                execution_mode=ToolExecutionMode.ASYNC,
                concurrency_group=ToolConcurrencyGroup.KNOWLEDGE,
                timeout_ms=12_000,
                retry_policy=ToolRetryPolicy(
                    max_retries=1,
                    backoff_ms=200,
                    retry_on=("transient_db_error", "transient_network_error"),
                ),
                idempotent=True,
            )
        if category == ToolCategory.VERIFICATION:
            return cls(
                execution_mode=ToolExecutionMode.THREAD_BRIDGE,
                concurrency_group=ToolConcurrencyGroup.VERIFY,
                timeout_ms=8_000,
                retry_policy=ToolRetryPolicy(),
                idempotent=True,
            )
        if category in (ToolCategory.PRIMITIVE_ACTION, ToolCategory.COMPOSITE_ACTION):
            return cls(
                execution_mode=ToolExecutionMode.THREAD_BRIDGE,
                concurrency_group=ToolConcurrencyGroup.ACTION,
                timeout_ms=15_000,
                retry_policy=ToolRetryPolicy(),
                idempotent=False,
            )
        return cls(
            execution_mode=ToolExecutionMode.THREAD_BRIDGE,
            concurrency_group=ToolConcurrencyGroup.QUERY,
            timeout_ms=8_000,
            retry_policy=ToolRetryPolicy(),
            idempotent=True,
        )

    @classmethod
    def from_dict(
        cls,
        value: Mapping[str, Any],
        *,
        fallback: "ToolExecutionContract | None" = None,
    ) -> "ToolExecutionContract":
        base = fallback or cls.defaults_for_category(ToolCategory.GAME_BASIC_QUERY)
        execution_mode = ToolExecutionMode.parse(
            _read_str_with_default(value.get("execution_mode"), base.execution_mode.value),
            "execution.execution_mode",
        )
        concurrency_group = ToolConcurrencyGroup.parse(
            _read_str_with_default(value.get("concurrency_group"), base.concurrency_group.value),
            "execution.concurrency_group",
        )
        timeout_ms = _require_positive_int(value.get("timeout_ms", base.timeout_ms), "execution.timeout_ms")
        raw_retry_policy = value.get("retry_policy")
        if raw_retry_policy is None:
            retry_policy = base.retry_policy
        else:
            retry_policy = ToolRetryPolicy.from_dict(
                _require_mapping(raw_retry_policy, "execution.retry_policy"),
                fallback=base.retry_policy,
            )
        idempotent = value.get("idempotent", base.idempotent)
        if not isinstance(idempotent, bool):
            raise TypeError("execution.idempotent must be a boolean")
        return cls(
            execution_mode=execution_mode,
            concurrency_group=concurrency_group,
            timeout_ms=timeout_ms,
            retry_policy=retry_policy,
            idempotent=idempotent,
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "execution_mode": self.execution_mode.value,
            "concurrency_group": self.concurrency_group.value,
            "timeout_ms": self.timeout_ms,
            "retry_policy": self.retry_policy.to_dict(),
            "idempotent": self.idempotent,
        }


@dataclass(frozen=True)
class ToolSpec:
    name: str
    source: ToolSource
    category: ToolCategory
    scope: ToolScope
    risk_level: ToolRiskLevel
    description: str
    side_effect: str
    wraps: tuple[str, ...] = field(default_factory=tuple)
    input_schema: Mapping[str, Any] = field(default_factory=dict)
    output_schema: Mapping[str, Any] = field(default_factory=dict)
    tags: tuple[str, ...] = field(default_factory=tuple)
    preconditions: tuple[str, ...] = field(default_factory=tuple)
    notes: str | None = None
    execution: ToolExecutionContract = field(
        default_factory=lambda: ToolExecutionContract.defaults_for_category(ToolCategory.GAME_BASIC_QUERY)
    )

    @classmethod
    def from_dict(
        cls,
        data: Mapping[str, Any],
        *,
        default_execution: ToolExecutionContract | None = None,
    ) -> "ToolSpec":
        name = _require_str(data, "name")
        source = ToolSource.parse(_require_str(data, "source"), "source")
        category = ToolCategory.parse(_require_str(data, "category"), "category")
        scope = ToolScope.parse(_require_str(data, "scope"), "scope")
        risk_level = ToolRiskLevel.parse(_require_str(data, "risk_level"), "risk_level")
        description = _require_str(data, "description")
        side_effect = _require_str(data, "side_effect")
        wraps = tuple(_require_str_list(data.get("wraps", []), "wraps"))
        input_schema = _require_mapping(data.get("input_schema", {}), "input_schema")
        output_schema = _require_mapping(data.get("output_schema", {}), "output_schema")
        tags = tuple(_require_str_list(data.get("tags", []), "tags"))
        preconditions = tuple(_require_str_list(data.get("preconditions", []), "preconditions"))
        notes = data.get("notes")
        if notes is not None and not isinstance(notes, str):
            raise TypeError("notes must be a string when provided")
        execution_fallback = default_execution or ToolExecutionContract.defaults_for_category(category)
        raw_execution = data.get("execution")
        if raw_execution is None:
            execution = execution_fallback
        else:
            execution = ToolExecutionContract.from_dict(
                _require_mapping(raw_execution, "execution"),
                fallback=execution_fallback,
            )
        return cls(
            name=name,
            source=source,
            category=category,
            scope=scope,
            risk_level=risk_level,
            description=description,
            side_effect=side_effect,
            wraps=wraps,
            input_schema=input_schema,
            output_schema=output_schema,
            tags=tags,
            preconditions=preconditions,
            notes=notes,
            execution=execution,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": self.name,
            "source": self.source.value,
            "category": self.category.value,
            "scope": self.scope.value,
            "risk_level": self.risk_level.value,
            "description": self.description,
            "side_effect": self.side_effect,
            "wraps": list(self.wraps),
            "input_schema": dict(self.input_schema),
            "output_schema": dict(self.output_schema),
            "tags": list(self.tags),
            "preconditions": list(self.preconditions),
            "execution": self.execution.to_dict(),
        }
        if self.notes:
            payload["notes"] = self.notes
        return payload


@dataclass(frozen=True)
class ToolManifest:
    manifest_name: str
    version: str
    tool_group: ToolCategory
    description: str
    tools: tuple[ToolSpec, ...]
    status: str = "active"
    todo_items: tuple[str, ...] = field(default_factory=tuple)
    execution_defaults: ToolExecutionContract = field(
        default_factory=lambda: ToolExecutionContract.defaults_for_category(ToolCategory.GAME_BASIC_QUERY)
    )

    @classmethod
    def from_dict(cls, data: Mapping[str, Any]) -> "ToolManifest":
        manifest_name = _require_str_any(data, ("manifest_name", "config_name"))
        version = _require_str(data, "version")
        group_value = _require_str_any(data, ("tool_group", "category_group"))
        tool_group = ToolCategory.parse(group_value, "tool_group")
        description = _require_str(data, "description")
        status = data.get("status", "active")
        if not isinstance(status, str) or not status.strip():
            raise TypeError("status must be a non-empty string")
        todo_items = tuple(_require_str_list(data.get("todo_items", []), "todo_items"))
        fallback_execution = ToolExecutionContract.defaults_for_category(tool_group)
        raw_execution_defaults = data.get("execution_defaults")
        if raw_execution_defaults is None:
            execution_defaults = fallback_execution
        else:
            execution_defaults = ToolExecutionContract.from_dict(
                _require_mapping(raw_execution_defaults, "execution_defaults"),
                fallback=fallback_execution,
            )
        raw_tools = data.get("tools", [])
        if not isinstance(raw_tools, list):
            raise TypeError("tools must be a list")
        tools = tuple(
            ToolSpec.from_dict(item, default_execution=execution_defaults) for item in raw_tools
        )
        return cls(
            manifest_name=manifest_name,
            version=version,
            tool_group=tool_group,
            description=description,
            tools=tools,
            status=status,
            todo_items=todo_items,
            execution_defaults=execution_defaults,
        )

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "manifest_name": self.manifest_name,
            "version": self.version,
            "tool_group": self.tool_group.value,
            "description": self.description,
            "status": self.status,
            "execution_defaults": self.execution_defaults.to_dict(),
            "tools": [tool.to_dict() for tool in self.tools],
        }
        if self.todo_items:
            payload["todo_items"] = list(self.todo_items)
        return payload


def _require_str(data: Mapping[str, Any], key: str) -> str:
    value = data.get(key)
    if not isinstance(value, str) or not value.strip():
        raise TypeError(f"{key} must be a non-empty string")
    return value


def _require_str_any(data: Mapping[str, Any], keys: tuple[str, ...]) -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value
    joined = ", ".join(keys)
    raise TypeError(f"one of [{joined}] must be a non-empty string")


def _require_mapping(value: Any, key: str) -> Mapping[str, Any]:
    if not isinstance(value, Mapping):
        raise TypeError(f"{key} must be a mapping")
    return value


def _require_positive_int(value: Any, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise TypeError(f"{key} must be a positive integer")
    return value


def _require_non_negative_int(value: Any, key: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise TypeError(f"{key} must be a non-negative integer")
    return value


def _read_str_with_default(value: Any, default: str) -> str:
    if value is None:
        return default
    if not isinstance(value, str) or not value.strip():
        raise TypeError("string value must be non-empty when provided")
    return value


def _require_str_list(value: Any, key: str) -> list[str]:
    if not isinstance(value, list):
        raise TypeError(f"{key} must be a list of strings")
    items: list[str] = []
    for item in value:
        if not isinstance(item, str):
            raise TypeError(f"{key} must be a list of strings")
        items.append(item)
    return items
