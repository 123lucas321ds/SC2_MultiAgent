from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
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


def _coerce_float(value: Any) -> float | None:
    try:
        return float(value)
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


def _to_point2_if_available(point: tuple[float, float]) -> Any:
    try:
        from sc2.position import Point2  # type: ignore

        return Point2(point)
    except Exception:
        return point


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


@dataclass(frozen=True)
class _PositionReservation:
    reservation_id: str
    structure_type: str | None
    position_xy: tuple[float, float]
    created_cycle: int
    expires_cycle: int


class _CallableProxy:
    def __init__(self, fn: Callable[..., Any]) -> None:
        self._fn = fn

    def invoke(self, *args: Any, **kwargs: Any) -> Any:
        return self._fn(*args, **kwargs)


class CompositeActionService:
    def __init__(
        self,
        bot_ai_lookup: Callable[[str | None], Any | None] | None = None,
        bot_ai_adapter: BotAIAsyncAdapter | None = None,
    ) -> None:
        self._bot_ai_lookup = bot_ai_lookup or get_bound_bot_ai
        self._bot_ai_adapter = bot_ai_adapter or BotAIAsyncAdapter(bot_lookup=self._bot_ai_lookup)
        self._reservation_seq = 0
        self._reservations: dict[str, list[_PositionReservation]] = {}

    def _require_bot_ai(self, instance_id: str | None, tool_name: str) -> tuple[Any | None, Mapping[str, Any] | None]:
        bot_ai = self._bot_ai_adapter.get_bot_ai(instance_id)
        if bot_ai is None:
            return None, {
                "ok": False,
                "tool_name": tool_name,
                "error": "bot_ai_unavailable",
                "message": "bind BotAI via GameInstance.bind_bot_ai(bot_ai) before calling composite_action tools.",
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

    def _resolve_position_xy(self, raw: Any) -> tuple[float, float] | None:
        point = _normalize_point(raw)
        if isinstance(point, tuple) and len(point) >= 2:
            x = _coerce_float(point[0])
            y = _coerce_float(point[1])
            if x is None or y is None:
                return None
            return (x, y)
        x = _coerce_float(getattr(point, "x", None))
        y = _coerce_float(getattr(point, "y", None))
        if x is None or y is None:
            return None
        return (x, y)

    def _resolve_unit_type(self, value: Any) -> Any:
        return _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", value)

    @staticmethod
    def _distance_sq(a: tuple[float, float], b: tuple[float, float]) -> float:
        dx = a[0] - b[0]
        dy = a[1] - b[1]
        return dx * dx + dy * dy

    @staticmethod
    def _current_cycle(inputs: Mapping[str, Any]) -> int:
        return int(inputs.get("execution_cycle", inputs.get("react_round", 0)) or 0)

    def _cleanup_expired_reservations(self, instance_id: str | None, current_cycle: int) -> None:
        key = str(instance_id or "default")
        rows = self._reservations.get(key, [])
        self._reservations[key] = [item for item in rows if item.expires_cycle >= current_cycle]

    # botai_ composite tools
    def botai_build(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_build"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        building_raw = inputs.get("building", inputs.get("build_type", inputs.get("structure_type")))
        if building_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "building_required"}
        building = self._resolve_unit_type(building_raw)
        near = self._resolve_target_from_inputs(bot_ai, inputs, "near", "position", "target")
        if near is None:
            return {"ok": False, "tool_name": tool_name, "error": "near_required"}
        kwargs: dict[str, Any] = {}
        max_distance = _coerce_int(inputs.get("max_distance"))
        if max_distance is not None and max_distance > 0:
            kwargs["max_distance"] = max_distance
        worker = self._resolve_unit(bot_ai, inputs.get("build_worker", inputs.get("worker_tag")))
        if worker is not None:
            kwargs["build_worker"] = worker
        response = self._invoke_bot(instance_id, bot_ai, "build", building, near, **kwargs)
        if not response.get("ok"):
            return {**response, "tool_name": tool_name}
        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": bool(response.get("value")),
            "building": _enum_name(building),
            "near": _serialize_point(near),
            "worker_tag": _coerce_int(getattr(worker, "tag", None)) if worker is not None else None,
            "command_result": _serialize_value(response.get("value")),
        }

    def botai_distribute_workers(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_distribute_workers"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        kwargs: dict[str, Any] = {}
        ratio = inputs.get("resource_ratio")
        if ratio is not None:
            kwargs["resource_ratio"] = ratio
        response = self._invoke_bot(instance_id, bot_ai, "distribute_workers", **kwargs)
        if not response.get("ok"):
            retry = self._invoke_bot(instance_id, bot_ai, "distribute_workers")
            if not retry.get("ok"):
                return {**response, "tool_name": tool_name}
            response = {**retry, "ratio_fallback": True}
        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": True,
            "ratio_fallback": bool(response.get("ratio_fallback", False)),
            "command_result": _serialize_value(response.get("value")),
        }

    def botai_expand_now(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_expand_now"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        kwargs: dict[str, Any] = {}
        building_raw = inputs.get("building")
        if building_raw is not None:
            kwargs["building"] = self._resolve_unit_type(building_raw)
        max_distance = _coerce_int(inputs.get("max_distance"))
        if max_distance is not None and max_distance > 0:
            kwargs["max_distance"] = max_distance
        location = self._resolve_target_from_inputs(bot_ai, inputs, "location", "target", "position")
        if location is not None:
            kwargs["location"] = location
        response = self._invoke_bot(instance_id, bot_ai, "expand_now", **kwargs)
        if not response.get("ok"):
            return {**response, "tool_name": tool_name}
        return {
            "ok": True,
            "tool_name": tool_name,
            "queued": bool(response.get("value")),
            "selected_location": _serialize_point(location),
            "command_result": _serialize_value(response.get("value")),
        }

    def botai_train(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_train"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit_type_raw = inputs.get("unit_type")
        if unit_type_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "unit_type_required"}
        unit_type = self._resolve_unit_type(unit_type_raw)
        amount = _coerce_int(inputs.get("amount"))
        closest_to = self._resolve_target_from_inputs(bot_ai, inputs, "closest_to", "target", "position")
        kwargs: dict[str, Any] = {}
        if amount is not None and amount > 0:
            kwargs["amount"] = amount
        if closest_to is not None:
            kwargs["closest_to"] = closest_to
        response = self._invoke_bot(instance_id, bot_ai, "train", unit_type, **kwargs)
        if not response.get("ok"):
            # Signature compatibility fallback.
            fallback = self._invoke_bot(instance_id, bot_ai, "train", unit_type)
            if not fallback.get("ok"):
                return {**response, "tool_name": tool_name}
            response = {**fallback, "signature_fallback": True}
        value = response.get("value")
        trained_count = _coerce_int(value)
        if trained_count is None:
            trained_count = 1 if bool(value) else 0
        return {
            "ok": True,
            "tool_name": tool_name,
            "trained_count": trained_count,
            "signature_fallback": bool(response.get("signature_fallback", False)),
            "command_result": _serialize_value(value),
        }

    # legacy composite tools
    def legacy_building_issue_build_structure(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_building_issue_build_structure"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure_type_raw = inputs.get("structure_type", inputs.get("building"))
        if structure_type_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "structure_type_required"}
        structure_type = self._resolve_unit_type(structure_type_raw)
        position = self._resolve_target_from_inputs(bot_ai, inputs, "position", "target", "near")
        if position is None:
            return {"ok": False, "tool_name": tool_name, "error": "position_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None

        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("build_worker", inputs.get("worker"))))
        if worker is None:
            select_result = self._invoke_bot(instance_id, bot_ai, "select_build_worker", position, force=True)
            if select_result.get("ok"):
                worker = select_result.get("value")
        if worker is None:
            return {"ok": False, "tool_name": tool_name, "error": "worker_not_found"}

        build_method = getattr(worker, "build", None)
        if not callable(build_method):
            return {"ok": False, "tool_name": tool_name, "error": "worker_build_method_missing"}
        kwargs: dict[str, Any] = {}
        if queue is not None:
            kwargs["queue"] = queue
        response = self._invoke_with_queue_fallback(
            instance_id,
            f"{tool_name}.worker.build",
            build_method,
            structure_type,
            position,
            **kwargs,
        )
        if not response.get("ok"):
            # Fallback to BotAI.build if worker method path fails.
            fallback = self._invoke_bot(
                instance_id,
                bot_ai,
                "build",
                structure_type,
                position,
                build_worker=worker,
            )
            if not fallback.get("ok"):
                return {**response, "tool_name": tool_name}
            response = {**fallback, "fallback": "botai_build"}

        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": True,
            "worker_tag": _coerce_int(getattr(worker, "tag", None)),
            "structure_type": _enum_name(structure_type),
            "position": _serialize_point(position),
            "fallback": response.get("fallback"),
            "command_result": _serialize_value(response.get("value")),
            "queue_fallback": bool(response.get("queue_fallback", False)),
        }

    def legacy_building_reserve_position(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_building_reserve_position"
        current_cycle = self._current_cycle(inputs)
        key = str(instance_id or "default")
        self._cleanup_expired_reservations(instance_id, current_cycle)

        action = str(inputs.get("reservation_action", "reserve")).strip().lower()
        if action == "release":
            reservation_id = str(inputs.get("reservation_id", "")).strip()
            if not reservation_id:
                return {"ok": False, "tool_name": tool_name, "error": "reservation_id_required"}
            existing = self._reservations.get(key, [])
            remained = [item for item in existing if item.reservation_id != reservation_id]
            if len(remained) == len(existing):
                return {"ok": False, "tool_name": tool_name, "error": "reservation_not_found", "reservation_id": reservation_id}
            self._reservations[key] = remained
            return {"ok": True, "tool_name": tool_name, "released": True, "reservation_id": reservation_id}

        position_raw = inputs.get("position", inputs.get("target"))
        position_xy = self._resolve_position_xy(position_raw)
        if position_xy is None:
            return {"ok": False, "tool_name": tool_name, "error": "position_required"}
        ttl = _coerce_int(inputs.get("reservation_ttl"))
        if ttl is None or ttl <= 0:
            ttl = 2
        proximity = _coerce_float(inputs.get("proximity_radius"))
        if proximity is None or proximity <= 0:
            proximity = 1.0
        radius_sq = proximity * proximity

        current_rows = list(self._reservations.get(key, []))
        for item in current_rows:
            if self._distance_sq(item.position_xy, position_xy) <= radius_sq:
                return {
                    "ok": False,
                    "tool_name": tool_name,
                    "error": "position_already_reserved",
                    "conflict_reservation_id": item.reservation_id,
                    "position": {"x": position_xy[0], "y": position_xy[1]},
                }

        self._reservation_seq += 1
        reservation_id = f"reserve::{key}::{self._reservation_seq:05d}"
        structure_type = _enum_name(self._resolve_unit_type(inputs.get("structure_type"))) if inputs.get("structure_type") else None
        entry = _PositionReservation(
            reservation_id=reservation_id,
            structure_type=structure_type,
            position_xy=position_xy,
            created_cycle=current_cycle,
            expires_cycle=current_cycle + ttl,
        )
        current_rows.append(entry)
        self._reservations[key] = current_rows
        return {
            "ok": True,
            "tool_name": tool_name,
            "reservation_id": reservation_id,
            "position": {"x": position_xy[0], "y": position_xy[1]},
            "structure_type": structure_type,
            "created_cycle": current_cycle,
            "expires_cycle": entry.expires_cycle,
            "ttl": ttl,
        }

    def legacy_combat_issue_focus_fire(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_issue_focus_fire"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error

        units = self._resolve_units(bot_ai, inputs)
        if not units:
            return {"ok": False, "tool_name": tool_name, "error": "units_not_found"}

        raw_priorities = inputs.get("target_priority", inputs.get("target_tags", inputs.get("targets")))
        targets: list[Any] = []
        if isinstance(raw_priorities, list):
            for item in raw_priorities:
                resolved = self._resolve_target(bot_ai, item)
                if resolved is not None:
                    targets.append(resolved)
        else:
            single = self._resolve_target_from_inputs(bot_ai, inputs, "target", "target_tag")
            if single is not None:
                targets.append(single)
        if not targets:
            return {"ok": False, "tool_name": tool_name, "error": "targets_required"}

        round_robin = _resolve_bool(inputs.get("round_robin"), default=False)
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None
        accepted_tags: list[int] = []
        rejected_tags: list[int | None] = []
        issued: list[dict[str, Any]] = []
        for idx, unit in enumerate(units):
            target = targets[idx % len(targets)] if round_robin else targets[0]
            attack_method = getattr(unit, "attack", None)
            if not callable(attack_method):
                rejected_tags.append(_coerce_int(getattr(unit, "tag", None)))
                issued.append({"ok": False, "error": "unit_attack_method_missing"})
                continue
            kwargs: dict[str, Any] = {}
            if queue is not None:
                kwargs["queue"] = queue
            result = self._invoke_with_queue_fallback(
                instance_id,
                f"{tool_name}.unit.attack",
                attack_method,
                target,
                **kwargs,
            )
            issued.append(dict(result))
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
            "issued_commands": issued,
        }

    def legacy_producer_enqueue_training(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_producer_enqueue_training"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit_type_raw = inputs.get("unit_type")
        if unit_type_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "unit_type_required"}
        unit_type = self._resolve_unit_type(unit_type_raw)
        queue = _resolve_bool(inputs.get("queue"), default=True) if "queue" in inputs else None

        producer = self._resolve_unit(bot_ai, inputs.get("producer_tag", inputs.get("producer")))
        if producer is None:
            structures = _to_list(getattr(bot_ai, "structures", []))
            ready = [item for item in structures if bool(getattr(item, "is_ready", True))]
            producer = ready[0] if ready else (structures[0] if structures else None)
        if producer is None:
            return {"ok": False, "tool_name": tool_name, "error": "producer_not_found"}

        train_method = getattr(producer, "train", None)
        if not callable(train_method):
            return {"ok": False, "tool_name": tool_name, "error": "producer_train_method_missing"}
        kwargs: dict[str, Any] = {}
        if queue is not None:
            kwargs["queue"] = queue
        response = self._invoke_with_queue_fallback(
            instance_id,
            f"{tool_name}.producer.train",
            train_method,
            unit_type,
            **kwargs,
        )
        if not response.get("ok"):
            # Fallback to BotAI.train batch path.
            fallback = self._invoke_bot(instance_id, bot_ai, "train", unit_type, amount=1)
            if not fallback.get("ok"):
                return {**response, "tool_name": tool_name}
            response = {**fallback, "fallback": "botai_train"}
        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": True,
            "producer_tag": _coerce_int(getattr(producer, "tag", None)),
            "unit_type": _enum_name(unit_type),
            "fallback": response.get("fallback"),
            "command_result": _serialize_value(response.get("value")),
            "queue_fallback": bool(response.get("queue_fallback", False)),
        }

    def legacy_worker_assign_build_task(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_assign_build_task"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure_type_raw = inputs.get("structure_type", inputs.get("building"))
        if structure_type_raw is None:
            return {"ok": False, "tool_name": tool_name, "error": "structure_type_required"}
        structure_type = self._resolve_unit_type(structure_type_raw)
        target = self._resolve_target_from_inputs(bot_ai, inputs, "placement_target", "position", "target", "near")
        if target is None:
            return {"ok": False, "tool_name": tool_name, "error": "build_target_required"}
        queue = _resolve_bool(inputs.get("queue"), default=False) if "queue" in inputs else None

        worker = self._resolve_unit(bot_ai, inputs.get("worker_tag", inputs.get("worker")))
        if worker is None:
            pick = self._invoke_bot(instance_id, bot_ai, "select_build_worker", target, force=True)
            if pick.get("ok"):
                worker = pick.get("value")
        if worker is None:
            return {"ok": False, "tool_name": tool_name, "error": "worker_not_found"}

        build_method = getattr(worker, "build", None)
        if not callable(build_method):
            return {"ok": False, "tool_name": tool_name, "error": "worker_build_method_missing"}
        kwargs: dict[str, Any] = {}
        if queue is not None:
            kwargs["queue"] = queue
        response = self._invoke_with_queue_fallback(
            instance_id,
            f"{tool_name}.worker.build",
            build_method,
            structure_type,
            target,
            **kwargs,
        )
        if not response.get("ok"):
            fallback = self._invoke_bot(
                instance_id,
                bot_ai,
                "build",
                structure_type,
                target,
                build_worker=worker,
            )
            if not fallback.get("ok"):
                return {**response, "tool_name": tool_name}
            response = {**fallback, "fallback": "botai_build"}

        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": True,
            "worker_tag": _coerce_int(getattr(worker, "tag", None)),
            "structure_type": _enum_name(structure_type),
            "expected_travel_state": "en_route_or_constructing",
            "fallback": response.get("fallback"),
            "target": _serialize_point(target),
            "command_result": _serialize_value(response.get("value")),
            "queue_fallback": bool(response.get("queue_fallback", False)),
        }

    def legacy_worker_rebalance_workers(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_rebalance_workers"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        workers = _to_list(getattr(bot_ai, "workers", []))
        before_total = len(workers)
        before_idle = sum(1 for item in workers if bool(getattr(item, "is_idle", False)))
        result = self.botai_distribute_workers(instance_id, inputs)
        if not result.get("ok"):
            return {**result, "tool_name": tool_name}
        return {
            "ok": True,
            "tool_name": tool_name,
            "accepted": True,
            "migration_plan": {
                "workers_before": before_total,
                "idle_before": before_idle,
                "base_filters": _to_list(inputs.get("base_filters")),
            },
            "command_result": result.get("command_result"),
        }


def build_composite_action_handlers(service: CompositeActionService | None = None) -> dict[str, ToolHandler]:
    action_service = service or CompositeActionService()
    return {
        "botai_build": action_service.botai_build,
        "botai_distribute_workers": action_service.botai_distribute_workers,
        "botai_expand_now": action_service.botai_expand_now,
        "botai_train": action_service.botai_train,
        "legacy_building_issue_build_structure": action_service.legacy_building_issue_build_structure,
        "legacy_building_reserve_position": action_service.legacy_building_reserve_position,
        "legacy_combat_issue_focus_fire": action_service.legacy_combat_issue_focus_fire,
        "legacy_producer_enqueue_training": action_service.legacy_producer_enqueue_training,
        "legacy_worker_assign_build_task": action_service.legacy_worker_assign_build_task,
        "legacy_worker_rebalance_workers": action_service.legacy_worker_rebalance_workers,
    }
