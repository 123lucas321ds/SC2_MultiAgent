from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from typing import Any

from runtime.bot_ai_async_adapter import BotAIAsyncAdapter
from runtime.bot_ai_registry import get_bound_bot_ai
from tools.executor import ToolHandler


def _to_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, tuple):
        return list(value)
    if isinstance(value, Iterable) and not isinstance(value, (str, bytes, Mapping)):
        return list(value)
    return [value]


def _coerce_int(value: Any) -> int | None:
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _resolve_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, str):
        normalized = value.strip().lower()
        if normalized in {"1", "true", "yes", "y", "on"}:
            return True
        if normalized in {"0", "false", "no", "n", "off"}:
            return False
    return bool(value)


def _enum_name(value: Any) -> str | None:
    if value is None:
        return None
    name = getattr(value, "name", None)
    if isinstance(name, str):
        return name
    return str(value)


def _resolve_enum(module_name: str, enum_name: str, raw: Any) -> Any:
    if not isinstance(raw, str):
        return raw
    token = raw.strip().split(".")[-1].upper().replace(" ", "_")
    if not token:
        return raw
    try:
        module = __import__(module_name, fromlist=[enum_name])
        enum_type = getattr(module, enum_name)
        members = getattr(enum_type, "__members__", {})
        return members.get(token, raw)
    except Exception:
        return raw


def _normalize_point(value: Any) -> Any:
    if isinstance(value, Mapping) and "x" in value and "y" in value:
        try:
            point = (float(value["x"]), float(value["y"]))
        except (TypeError, ValueError):
            return value
        return _to_point2_if_available(point)
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        try:
            point = (float(value[0]), float(value[1]))
        except (TypeError, ValueError):
            return value
        return _to_point2_if_available(point)
    return value


def _to_point2_if_available(point: tuple[float, float]) -> Any:
    try:
        from sc2.position import Point2  # type: ignore

        return Point2(point)
    except Exception:
        return point


def _serialize_point(value: Any) -> Mapping[str, Any] | None:
    if value is None:
        return None
    x = getattr(value, "x", None)
    y = getattr(value, "y", None)
    z = getattr(value, "z", None)
    if x is not None and y is not None:
        payload: dict[str, Any] = {"x": float(x), "y": float(y)}
        if z is not None:
            payload["z"] = float(z)
        return payload
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        payload = {"x": float(value[0]), "y": float(value[1])}
        if len(value) >= 3:
            payload["z"] = float(value[2])
        return payload
    return {"value": str(value)}


def _serialize_unit(unit: Any) -> Mapping[str, Any] | None:
    if unit is None:
        return None
    return {
        "tag": _coerce_int(getattr(unit, "tag", None)),
        "type": _enum_name(getattr(unit, "type_id", None)),
        "position": _serialize_point(getattr(unit, "position", None)),
        "is_idle": bool(getattr(unit, "is_idle", False)),
        "is_ready": bool(getattr(unit, "is_ready", False)),
    }


def _serialize_value(value: Any) -> Any:
    if value is None:
        return None
    if isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, (list, tuple)):
        return [_serialize_value(item) for item in value]
    if hasattr(value, "tag") or hasattr(value, "type_id"):
        return _serialize_unit(value)
    return {"repr": str(value)}


class _CallableProxy:
    def __init__(self, fn: Callable[..., Any]) -> None:
        self._fn = fn

    def invoke(self, *args: Any, **kwargs: Any) -> Any:
        return self._fn(*args, **kwargs)


class PrimitiveActionService:
    def __init__(
        self,
        bot_ai_lookup: Callable[[str | None], Any | None] | None = None,
        bot_ai_adapter: BotAIAsyncAdapter | None = None,
    ) -> None:
        self._bot_ai_lookup = bot_ai_lookup or get_bound_bot_ai
        self._bot_ai_adapter = bot_ai_adapter or BotAIAsyncAdapter(bot_lookup=self._bot_ai_lookup)

    def _require_bot_ai(self, instance_id: str | None, tool_name: str) -> tuple[Any | None, Mapping[str, Any] | None]:
        bot_ai = self._bot_ai_adapter.get_bot_ai(instance_id)
        if bot_ai is None:
            return None, {
                "ok": False,
                "tool_name": tool_name,
                "error": "bot_ai_unavailable",
                "message": "bind BotAI via GameInstance.bind_bot_ai(bot_ai) before calling primitive_action tools.",
                "instance_id": instance_id,
            }
        return bot_ai, None

    def _invoke_bot(
        self,
        instance_id: str | None,
        bot_ai: Any,
        method_name: str,
        *args: Any,
        **kwargs: Any,
    ) -> Mapping[str, Any]:
        result = self._bot_ai_adapter.invoke_sync(
            instance_id=instance_id,
            bot_ai=bot_ai,
            method_name=method_name,
            args=args,
            kwargs=kwargs,
        )
        if result.ok:
            return {"ok": True, "value": result.value}
        return {
            "ok": False,
            "error": result.error_code or "bot_ai_call_failed",
            "detail": result.detail,
            "method_name": method_name,
        }

    def _invoke_callable(
        self,
        instance_id: str | None,
        callable_name: str,
        target: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> Mapping[str, Any]:
        proxy = _CallableProxy(target)
        result = self._bot_ai_adapter.invoke_sync(
            instance_id=instance_id,
            bot_ai=proxy,
            method_name="invoke",
            args=args,
            kwargs=kwargs,
        )
        if result.ok:
            return {"ok": True, "value": result.value}
        return {
            "ok": False,
            "error": result.error_code or "bot_ai_call_failed",
            "detail": result.detail,
            "method_name": callable_name,
        }

    def _invoke_with_queue_fallback(
        self,
        instance_id: str | None,
        callable_name: str,
        target: Callable[..., Any],
        *args: Any,
        **kwargs: Any,
    ) -> Mapping[str, Any]:
        response = self._invoke_callable(instance_id, callable_name, target, *args, **kwargs)
        if response.get("ok") or "queue" not in kwargs:
            return response
        detail = str(response.get("detail", "")).lower()
        if not ("queue" in detail and ("unexpected keyword" in detail or "positional" in detail)):
            return response
        retry_kwargs = dict(kwargs)
        retry_kwargs.pop("queue", None)
        retried = self._invoke_callable(instance_id, callable_name, target, *args, **retry_kwargs)
        if retried.get("ok"):
            retried = {**retried, "queue_fallback": True}
        return retried

    @staticmethod
    def _find_unit_by_tag(bot_ai: Any, tag: int) -> Any | None:
        collections = (
            "units",
            "workers",
            "structures",
            "townhalls",
            "enemy_units",
            "enemy_structures",
            "mineral_field",
            "vespene_geyser",
            "gas_buildings",
        )
        for name in collections:
            group = getattr(bot_ai, name, None)
            if group is None:
                continue
            finder = getattr(group, "find_by_tag", None)
            if callable(finder):
                found = finder(tag)
                if found is not None:
                    return found
            for item in _to_list(group):
                if _coerce_int(getattr(item, "tag", None)) == tag:
                    return item
        return None

    def _resolve_unit(self, bot_ai: Any, raw: Any) -> Any | None:
        if raw is None:
            return None
        if not isinstance(raw, (str, int, Mapping)) and hasattr(raw, "tag"):
            return raw
        tag: int | None = None
        if isinstance(raw, Mapping):
            tag = _coerce_int(raw.get("tag"))
        if tag is None:
            tag = _coerce_int(raw)
        if tag is None:
            return None
        return self._find_unit_by_tag(bot_ai, tag)

    def _resolve_units(self, bot_ai: Any, inputs: Mapping[str, Any]) -> list[Any]:
        raw_units = inputs.get("units")
        if isinstance(raw_units, list) and raw_units and not isinstance(raw_units[0], (str, int, Mapping)):
            return list(raw_units)
        raw_tags = inputs.get("unit_tags", raw_units)
        if isinstance(raw_tags, list):
            resolved: list[Any] = []
            for item in raw_tags:
                unit = self._resolve_unit(bot_ai, item)
                if unit is not None:
                    resolved.append(unit)
            return resolved
        single = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        return [single] if single is not None else []

    def _resolve_target(self, bot_ai: Any, raw: Any) -> Any:
        if raw is None:
            return None
        if isinstance(raw, Mapping):
            if "x" in raw and "y" in raw:
                return _normalize_point(raw)
            unit = self._resolve_unit(bot_ai, raw)
            return unit if unit is not None else raw
        if isinstance(raw, (list, tuple)):
            return _normalize_point(raw)
        unit = self._resolve_unit(bot_ai, raw)
        if unit is not None:
            return unit
        return raw

    def _resolve_target_from_inputs(self, bot_ai: Any, inputs: Mapping[str, Any], *keys: str) -> Any:
        for key in keys:
            if key in inputs:
                resolved = self._resolve_target(bot_ai, inputs.get(key))
                if resolved is not None:
                    return resolved
        return None

    def _unit_command(
        self,
        *,
        tool_name: str,
        instance_id: str | None,
        bot_ai: Any,
        unit: Any | None,
        method_name: str,
        args: tuple[Any, ...] = (),
        queue: bool | None = None,
    ) -> Mapping[str, Any]:
        if unit is None:
            return {"ok": False, "tool_name": tool_name, "error": "unit_not_found"}
        method = getattr(unit, method_name, None)
        if not callable(method):
            return {
                "ok": False,
                "tool_name": tool_name,
                "error": "unit_method_missing",
                "method_name": method_name,
            }
        kwargs: dict[str, Any] = {}
        if queue is not None:
            kwargs["queue"] = queue
        response = self._invoke_with_queue_fallback(
            instance_id,
            f"{tool_name}.{method_name}",
            method,
            *args,
            **kwargs,
        )
        if not response.get("ok"):
            return {**response, "tool_name": tool_name, "unit_tag": _coerce_int(getattr(unit, "tag", None))}
        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": True,
            "unit_tag": _coerce_int(getattr(unit, "tag", None)),
            "command_result": _serialize_value(response.get("value")),
            "queue_fallback": bool(response.get("queue_fallback", False)),
        }

    def _group_unit_command(
        self,
        *,
        tool_name: str,
        instance_id: str | None,
        bot_ai: Any,
        units: list[Any],
        method_name: str,
        args_builder: Callable[[Any], tuple[Any, ...]],
        queue: bool | None = None,
    ) -> Mapping[str, Any]:
        if not units:
            return {"ok": False, "tool_name": tool_name, "error": "units_not_found"}
        accepted_tags: list[int] = []
        rejected_tags: list[int | None] = []
        outputs: list[dict[str, Any]] = []
        for unit in units:
            unit_args = args_builder(unit)
            result = self._unit_command(
                tool_name=tool_name,
                instance_id=instance_id,
                bot_ai=bot_ai,
                unit=unit,
                method_name=method_name,
                args=unit_args,
                queue=queue,
            )
            outputs.append(dict(result))
            tag = _coerce_int(getattr(unit, "tag", None))
            if result.get("ok"):
                if tag is not None:
                    accepted_tags.append(tag)
            else:
                rejected_tags.append(tag)
        return {
            "ok": len(accepted_tags) > 0,
            "tool_name": tool_name,
            "accepted_count": len(accepted_tags),
            "rejected_count": len(rejected_tags),
            "accepted_tags": accepted_tags,
            "rejected_tags": rejected_tags,
            "results": outputs,
        }

    def _resolve_upgrade(self, value: Any) -> Any:
        return _resolve_enum("sc2.ids.upgrade_id", "UpgradeId", value)

    def _resolve_unit_type(self, value: Any) -> Any:
        return _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", value)

    def _resolve_ability(self, value: Any) -> Any:
        return _resolve_enum("sc2.ids.ability_id", "AbilityId", value)

    # botai_*
    def botai_chat_send(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_chat_send"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        message = str(inputs.get("message", "")).strip()
        if not message:
            return {"ok": False, "tool_name": tool_name, "error": "message_required"}
        team_only = _resolve_bool(inputs.get("team_only"), default=False)
        response = self._invoke_bot(instance_id, bot_ai, "chat_send", message, team_only=team_only)
        if not response.get("ok"):
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "sent": True, "team_only": team_only}

    def botai_research(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_research"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        upgrade_raw = inputs.get("upgrade_type", inputs.get("upgrade_id"))
        if upgrade_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "upgrade_type_required"}
        response = self._invoke_bot(instance_id, bot_ai, "research", self._resolve_upgrade(upgrade_raw))
        if not response.get("ok"):
            return {**response, "tool_name": tool_name}
        value = response.get("value")
        return {
            "ok": True,
            "tool_name": tool_name,
            "started": bool(value),
            "facility": _serialize_unit(value) if value is not None and not isinstance(value, bool) else None,
        }

    # legacy_* action wrappers
    def legacy_building_manage_addon_slot(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_building_manage_addon_slot"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure = self._resolve_unit(bot_ai, inputs.get("structure_tag", inputs.get("structure")))
        if structure is None:
            return {"ok": False, "tool_name": tool_name, "error": "structure_not_found"}

        ability_raw = inputs.get("ability_id")
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        if ability_raw is not None:
            ability = self._resolve_ability(ability_raw)
            target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "position", "land_position")
            if not callable(structure):
                return {"ok": False, "tool_name": tool_name, "error": "unit_not_callable_for_ability"}
            args = (ability,) if target is None else (ability, target)
            response = self._invoke_with_queue_fallback(
                instance_id,
                f"{tool_name}.__call__",
                structure,
                *args,
                **({"queue": queue} if queue is not None else {}),
            )
            if not response.get("ok"):
                return {**response, "tool_name": tool_name}
            return {
                "ok": True,
                "tool_name": tool_name,
                "accepted": True,
                "structure_tag": _coerce_int(getattr(structure, "tag", None)),
                "command_result": _serialize_value(response.get("value")),
            }

        addon_action = str(inputs.get("addon_action", "reactor")).strip().lower()
        target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "position", "land_position")
        action_map: dict[str, tuple[str, tuple[Any, ...]]] = {
            "techlab": ("build_techlab", ()),
            "reactor": ("build_reactor", ()),
            "lift": ("lift", ()),
            "land": ("land", (target,)),
            "cancel": ("stop", ()),
        }
        if addon_action not in action_map:
            return {"ok": False, "tool_name": tool_name, "error": "unsupported_addon_action", "addon_action": addon_action}
        method_name, args = action_map[addon_action]
        if addon_action == "land" and target is None:
            return {"ok": False, "tool_name": tool_name, "error": "land_position_required"}
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=structure,
            method_name=method_name,
            args=args,
            queue=queue,
        )

    def legacy_building_resume_construction(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_building_resume_construction"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure = self._resolve_unit(bot_ai, inputs.get("structure_tag", inputs.get("structure")))
        if structure is None:
            return {"ok": False, "tool_name": tool_name, "error": "structure_not_found"}
        if bool(getattr(structure, "is_ready", False)):
            return {
                "ok": True,
                "tool_name": tool_name,
                "accepted": True,
                "status": "already_ready",
                "structure_tag": _coerce_int(getattr(structure, "tag", None)),
            }
        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("worker")))
        if worker is None:
            workers = _to_list(getattr(bot_ai, "workers", []))
            idle_workers = [item for item in workers if bool(getattr(item, "is_idle", False))]
            worker = idle_workers[0] if idle_workers else (workers[0] if workers else None)
        if worker is None:
            return {"ok": False, "tool_name": tool_name, "error": "worker_not_found"}
        repair_result = self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="repair",
            args=(structure,),
        )
        if repair_result.get("ok"):
            return {
                **repair_result,
                "structure_tag": _coerce_int(getattr(structure, "tag", None)),
                "worker_tag": _coerce_int(getattr(worker, "tag", None)),
            }
        smart_result = self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="smart",
            args=(structure,),
        )
        if smart_result.get("ok"):
            return {
                **smart_result,
                "fallback": "smart",
                "structure_tag": _coerce_int(getattr(structure, "tag", None)),
                "worker_tag": _coerce_int(getattr(worker, "tag", None)),
            }
        return smart_result

    def legacy_combat_issue_attack_move(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_issue_attack_move"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        units = self._resolve_units(bot_ai, inputs)
        target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "target_point", "target_tag", "position")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "target_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._group_unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            units=units,
            method_name="attack",
            args_builder=lambda _: (target,),
            queue=queue,
        )

    def legacy_combat_issue_hold_position(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_issue_hold_position"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        units = self._resolve_units(bot_ai, inputs)
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._group_unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            units=units,
            method_name="hold_position",
            args_builder=lambda _: (),
            queue=queue,
        )

    def legacy_combat_issue_patrol(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_issue_patrol"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        units = self._resolve_units(bot_ai, inputs)
        target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "patrol_point", "position")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "patrol_target_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._group_unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            units=units,
            method_name="patrol",
            args_builder=lambda _: (target,),
            queue=queue,
        )

    def legacy_combat_issue_retreat(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_issue_retreat"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        units = self._resolve_units(bot_ai, inputs)
        target = self._resolve_target_from_inputs(bot_ai, inputs, "fallback_point", "target", "position", "destination")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "retreat_point_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._group_unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            units=units,
            method_name="move",
            args_builder=lambda _: (target,),
            queue=queue,
        )

    def legacy_combat_issue_stop(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_issue_stop"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        units = self._resolve_units(bot_ai, inputs)
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._group_unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            units=units,
            method_name="stop",
            args_builder=lambda _: (),
            queue=queue,
        )

    def legacy_producer_cancel_training(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_producer_cancel_training"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        producer = self._resolve_unit(bot_ai, inputs.get("producer_tag", inputs.get("producer")))
        if producer is None:
            return {"ok": False, "tool_name": tool_name, "error": "producer_not_found"}
        for method_name in ("cancel_train", "cancel_queue", "cancel", "stop"):
            method = getattr(producer, method_name, None)
            if not callable(method):
                continue
            response = self._invoke_callable(instance_id, f"{tool_name}.{method_name}", method)
            if not response.get("ok"):
                return {**response, "tool_name": tool_name}
            return {
                "ok": True,
                "tool_name": tool_name,
                "accepted": True,
                "producer_tag": _coerce_int(getattr(producer, "tag", None)),
                "method_used": method_name,
                "command_result": _serialize_value(response.get("value")),
            }
        return {"ok": False, "tool_name": tool_name, "error": "cancel_method_unavailable"}

    def legacy_worker_assign_gather(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_assign_gather"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("worker")))
        target = self._resolve_target_from_inputs(bot_ai, inputs, "resource_target", "target", "target_tag", "resource_tag")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "resource_target_not_found"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="gather",
            args=(target,),
            queue=queue,
        )

    def legacy_worker_repair_target(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_repair_target"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("worker")))
        target = self._resolve_target_from_inputs(bot_ai, inputs, "repair_target_tag", "target_tag", "target")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "repair_target_not_found"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="repair",
            args=(target,),
            queue=queue,
        )

    def legacy_worker_return_resource(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_return_resource"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        workers = self._resolve_units(bot_ai, inputs)
        if not workers:
            worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("worker")))
            workers = [worker] if worker is not None else []
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._group_unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            units=workers,
            method_name="return_resource",
            args_builder=lambda _: (),
            queue=queue,
        )

    # unit_cmd_* tools
    def unit_cmd_attack(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_attack"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "target_tag", "position", "destination")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "target_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="attack",
            args=(target,),
            queue=queue,
        )

    def unit_cmd_build(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_build"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        build_type_raw = inputs.get("build_type", inputs.get("unit_type"))
        if build_type_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "build_type_required"}
        build_type = self._resolve_unit_type(build_type_raw)
        target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "position")
        args = (build_type,) if target is None else (build_type, target)
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="build",
            args=args,
            queue=queue,
        )

    def unit_cmd_build_gas(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_build_gas"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("unit_tag", inputs.get("worker"))))
        geyser = self._resolve_target_from_inputs(bot_ai, inputs, "geyser_tag", "target_tag", "geyser", "target")
        if geyser is None:
            return {"ok": False, "tool_name": tool_name, "error": "geyser_not_found"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="build_gas",
            args=(geyser,),
            queue=queue,
        )

    def unit_cmd_gather(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_gather"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("unit_tag", inputs.get("worker"))))
        resource = self._resolve_target_from_inputs(bot_ai, inputs, "resource_target", "target", "target_tag", "resource_tag")
        if resource is None:
            return {"ok": False, "tool_name": tool_name, "error": "resource_target_not_found"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="gather",
            args=(resource,),
            queue=queue,
        )

    def unit_cmd_hold_position(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_hold_position"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="hold_position",
            args=(),
            queue=queue,
        )

    def unit_cmd_move(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_move"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        destination = self._resolve_target_from_inputs(bot_ai, inputs, "destination", "target", "position")
        if destination is None:
            return {"ok": False, "tool_name": tool_name, "error": "destination_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="move",
            args=(destination,),
            queue=queue,
        )

    def unit_cmd_patrol(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_patrol"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        patrol_point = self._resolve_target_from_inputs(bot_ai, inputs, "patrol_point", "target", "position")
        if patrol_point is None:
            return {"ok": False, "tool_name": tool_name, "error": "patrol_point_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="patrol",
            args=(patrol_point,),
            queue=queue,
        )

    def unit_cmd_repair(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_repair"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("unit_tag", inputs.get("worker"))))
        target = self._resolve_target_from_inputs(bot_ai, inputs, "repair_target_tag", "target_tag", "target")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "repair_target_not_found"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="repair",
            args=(target,),
            queue=queue,
        )

    def unit_cmd_research(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_research"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure = self._resolve_unit(bot_ai, inputs.get("structure_tag", inputs.get("unit_tag", inputs.get("structure"))))
        upgrade_raw = inputs.get("upgrade_id", inputs.get("upgrade_type"))
        if upgrade_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "upgrade_id_required"}
        upgrade = self._resolve_upgrade(upgrade_raw)
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=structure,
            method_name="research",
            args=(upgrade,),
            queue=queue,
        )

    def unit_cmd_return_resource(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_return_resource"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("unit_tag", inputs.get("worker"))))
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=worker,
            method_name="return_resource",
            args=(),
            queue=queue,
        )

    def unit_cmd_smart(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_smart"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "target_tag", "position")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "target_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="smart",
            args=(target,),
            queue=queue,
        )

    def unit_cmd_stop(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_stop"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="stop",
            args=(),
            queue=queue,
        )

    def unit_cmd_train(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_train"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        unit_type_raw = inputs.get("unit_type", inputs.get("build_type"))
        if unit_type_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "unit_type_required"}
        unit_type = self._resolve_unit_type(unit_type_raw)
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=unit,
            method_name="train",
            args=(unit_type,),
            queue=queue,
        )

    def unit_cmd_use_ability(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_use_ability"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs.get("unit_tag", inputs.get("unit")))
        if unit is None:
            return {"ok": False, "tool_name": tool_name, "error": "unit_not_found"}
        if not callable(unit):
            return {"ok": False, "tool_name": tool_name, "error": "unit_not_callable_for_ability"}
        ability_raw = inputs.get("ability_id")
        if ability_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "ability_id_required"}
        ability = self._resolve_ability(ability_raw)
        target = self._resolve_target_from_inputs(bot_ai, inputs, "target", "target_tag", "position")
        args = (ability,) if target is None else (ability, target)
        kwargs: dict[str, Any] = {}
        if "queue" in inputs:
            kwargs["queue"] = _resolve_bool(inputs.get("queue"), default=False)
        response = self._invoke_with_queue_fallback(
            instance_id,
            f"{tool_name}.__call__",
            unit,
            *args,
            **kwargs,
        )
        if not response.get("ok"):
            return {**response, "tool_name": tool_name}
        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": True,
            "unit_tag": _coerce_int(getattr(unit, "tag", None)),
            "command_result": _serialize_value(response.get("value")),
            "queue_fallback": bool(response.get("queue_fallback", False)),
        }

    def unit_cmd_warp_in(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "unit_cmd_warp_in"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        warpgate = self._resolve_unit(bot_ai, inputs.get("warpgate_tag", inputs.get("unit_tag", inputs.get("warpgate"))))
        unit_type_raw = inputs.get("unit_type")
        if unit_type_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "unit_type_required"}
        unit_type = self._resolve_unit_type(unit_type_raw)
        position = self._resolve_target_from_inputs(bot_ai, inputs, "position", "target")
        if position is None:
            return {"ok": False, "tool_name": tool_name, "error": "position_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        return self._unit_command(
            tool_name=tool_name,
            instance_id=instance_id,
            bot_ai=bot_ai,
            unit=warpgate,
            method_name="warp_in",
            args=(unit_type, position),
            queue=queue,
        )


def build_primitive_action_handlers(service: PrimitiveActionService | None = None) -> dict[str, ToolHandler]:
    action_service = service or PrimitiveActionService()
    return {
        "botai_chat_send": action_service.botai_chat_send,
        "botai_research": action_service.botai_research,
        "legacy_building_manage_addon_slot": action_service.legacy_building_manage_addon_slot,
        "legacy_building_resume_construction": action_service.legacy_building_resume_construction,
        "legacy_combat_issue_attack_move": action_service.legacy_combat_issue_attack_move,
        "legacy_combat_issue_hold_position": action_service.legacy_combat_issue_hold_position,
        "legacy_combat_issue_patrol": action_service.legacy_combat_issue_patrol,
        "legacy_combat_issue_retreat": action_service.legacy_combat_issue_retreat,
        "legacy_combat_issue_stop": action_service.legacy_combat_issue_stop,
        "legacy_producer_cancel_training": action_service.legacy_producer_cancel_training,
        "legacy_worker_assign_gather": action_service.legacy_worker_assign_gather,
        "legacy_worker_repair_target": action_service.legacy_worker_repair_target,
        "legacy_worker_return_resource": action_service.legacy_worker_return_resource,
        "unit_cmd_attack": action_service.unit_cmd_attack,
        "unit_cmd_build": action_service.unit_cmd_build,
        "unit_cmd_build_gas": action_service.unit_cmd_build_gas,
        "unit_cmd_gather": action_service.unit_cmd_gather,
        "unit_cmd_hold_position": action_service.unit_cmd_hold_position,
        "unit_cmd_move": action_service.unit_cmd_move,
        "unit_cmd_patrol": action_service.unit_cmd_patrol,
        "unit_cmd_repair": action_service.unit_cmd_repair,
        "unit_cmd_research": action_service.unit_cmd_research,
        "unit_cmd_return_resource": action_service.unit_cmd_return_resource,
        "unit_cmd_smart": action_service.unit_cmd_smart,
        "unit_cmd_stop": action_service.unit_cmd_stop,
        "unit_cmd_train": action_service.unit_cmd_train,
        "unit_cmd_use_ability": action_service.unit_cmd_use_ability,
        "unit_cmd_warp_in": action_service.unit_cmd_warp_in,
    }
