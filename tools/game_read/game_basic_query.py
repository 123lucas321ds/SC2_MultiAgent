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


def _normalize_point(value: Any) -> Any:
    if isinstance(value, Mapping) and "x" in value and "y" in value:
        try:
            return (float(value["x"]), float(value["y"]))
        except (TypeError, ValueError):
            return value
    if isinstance(value, (list, tuple)) and len(value) >= 2:
        try:
            return (float(value[0]), float(value[1]))
        except (TypeError, ValueError):
            return value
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
    if isinstance(value, Mapping) and "x" in value and "y" in value:
        payload = {"x": value["x"], "y": value["y"]}
        if "z" in value:
            payload["z"] = value["z"]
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
        "build_progress": getattr(unit, "build_progress", None),
    }


def _serialize_order(order: Any) -> Mapping[str, Any]:
    return {
        "ability": _enum_name(getattr(order, "ability", None)),
        "progress": getattr(order, "progress", None),
        "target": str(getattr(order, "target", None)),
    }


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


class GameBasicQueryService:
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
                "message": "bind BotAI via GameInstance.bind_bot_ai(bot_ai) before calling game_basic_query tools.",
                "instance_id": instance_id,
            }
        return bot_ai, None

    def _invoke(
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
            "method_name": method_name,
            "detail": result.detail,
        }

    @staticmethod
    def _find_unit_by_tag(bot_ai: Any, tag: int) -> Any | None:
        for name in ("units", "workers", "structures", "enemy_units"):
            for unit in _to_list(getattr(bot_ai, name, [])):
                if _coerce_int(getattr(unit, "tag", None)) == tag:
                    return unit
        return None

    def _resolve_unit(self, bot_ai: Any, inputs: Mapping[str, Any]) -> Any | None:
        raw = inputs.get("unit")
        if raw is not None and not isinstance(raw, (str, int)):
            return raw
        tag = _coerce_int(inputs.get("unit_tag", raw))
        return self._find_unit_by_tag(bot_ai, tag) if tag is not None else None

    def _resolve_units(self, bot_ai: Any, inputs: Mapping[str, Any]) -> list[Any]:
        raw_units = inputs.get("units")
        if isinstance(raw_units, list) and raw_units and not isinstance(raw_units[0], (int, str, Mapping)):
            return list(raw_units)
        raw_tags = inputs.get("unit_tags", raw_units)
        if not isinstance(raw_tags, list):
            return []
        resolved: list[Any] = []
        for tag_raw in raw_tags:
            tag = _coerce_int(tag_raw)
            if tag is None:
                continue
            unit = self._find_unit_by_tag(bot_ai, tag)
            if unit is not None:
                resolved.append(unit)
        return resolved

    def _point_scalar(
        self,
        instance_id: str | None,
        inputs: Mapping[str, Any],
        *,
        tool_name: str,
        method_name: str,
        output_key: str,
        cast_bool: bool = False,
    ) -> Mapping[str, Any]:
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        point = _normalize_point(inputs.get("position"))
        response = self._invoke(instance_id, bot_ai, method_name, point)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        value = response["value"]
        if cast_bool:
            value = bool(value)
        return {"ok": True, "tool_name": tool_name, output_key: value}

    # botai_* query tools
    def botai_can_afford(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_can_afford"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        item_id = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("item_id"))
        check_supply_cost = bool(inputs.get("check_supply_cost", True))
        response = self._invoke(instance_id, bot_ai, "can_afford", item_id, check_supply_cost=check_supply_cost)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "can_afford": bool(response["value"])}

    def botai_can_cast(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_can_cast"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit = self._resolve_unit(bot_ai, inputs)
        if unit is None:
            return {"ok": False, "tool_name": tool_name, "error": "unit_not_found"}
        ability_id = _resolve_enum("sc2.ids.ability_id", "AbilityId", inputs.get("ability_id"))
        kwargs: dict[str, Any] = {}
        if inputs.get("target") is not None:
            kwargs["target"] = _normalize_point(inputs.get("target"))
        response = self._invoke(instance_id, bot_ai, "can_cast", unit, ability_id, **kwargs)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "can_cast": bool(response["value"])}

    def botai_can_feed(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_can_feed"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit_type = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("unit_type"))
        response = self._invoke(instance_id, bot_ai, "can_feed", unit_type)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "can_feed": bool(response["value"])}

    def botai_can_place_batch(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_can_place_batch"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure_type = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("structure_type"))
        positions = [_normalize_point(item) for item in _to_list(inputs.get("positions", []))]
        response = self._invoke(instance_id, bot_ai, "can_place", structure_type, positions)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        results = _to_list(response["value"])
        if len(results) != len(positions):
            results = [bool(response["value"])] * len(positions)
        return {
            "ok": True,
            "tool_name": tool_name,
            "positions": [_serialize_point(p) for p in positions],
            "per_position_can_place": [bool(x) for x in results],
        }

    def botai_can_place_single(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_can_place_single"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure_type = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("structure_type"))
        position = _normalize_point(inputs.get("position"))
        response = self._invoke(instance_id, bot_ai, "can_place_single", structure_type, position)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "can_place": bool(response["value"])}

    def botai_check_alert(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_check_alert"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        alert_code = _resolve_enum("sc2.ids.alert", "Alert", inputs.get("alert_code"))
        response = self._invoke(instance_id, bot_ai, "alert", alert_code)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "alert_active": bool(response["value"])}

    def botai_find_placement(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_find_placement"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure_type = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("structure_type"))
        near = _normalize_point(inputs.get("near"))
        max_distance = int(inputs.get("max_distance", 20))
        response = self._invoke(instance_id, bot_ai, "find_placement", structure_type, near, max_distance=max_distance)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "position_or_none": _serialize_point(response["value"])}

    def botai_get_available_abilities(
        self, instance_id: str | None, inputs: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        tool_name = "botai_get_available_abilities"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        units = self._resolve_units(bot_ai, inputs)
        ignore_resource = bool(inputs.get("ignore_resource_requirements", False))
        response = self._invoke(
            instance_id,
            bot_ai,
            "get_available_abilities",
            units,
            ignore_resource_requirements=ignore_resource,
        )
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        by_unit: list[dict[str, Any]] = []
        for idx, abilities in enumerate(_to_list(response["value"])):
            unit = units[idx] if idx < len(units) else None
            by_unit.append(
                {
                    "unit_tag": getattr(unit, "tag", None) if unit is not None else None,
                    "abilities": [_enum_name(item) for item in _to_list(abilities)],
                }
            )
        return {"ok": True, "tool_name": tool_name, "per_unit_available_abilities": by_unit}

    def botai_get_next_expansion(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_get_next_expansion"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        response = self._invoke(instance_id, bot_ai, "get_next_expansion")
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "expansion_point_or_none": _serialize_point(response["value"])}

    def botai_get_terrain_height(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._point_scalar(
            instance_id,
            inputs,
            tool_name="botai_get_terrain_height",
            method_name="get_terrain_height",
            output_key="terrain_height",
        )

    def botai_get_terrain_z_height(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._point_scalar(
            instance_id,
            inputs,
            tool_name="botai_get_terrain_z_height",
            method_name="get_terrain_z_height",
            output_key="terrain_z_height",
        )

    def botai_has_creep(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._point_scalar(
            instance_id,
            inputs,
            tool_name="botai_has_creep",
            method_name="has_creep",
            output_key="has_creep",
            cast_bool=True,
        )

    def botai_in_map_bounds(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._point_scalar(
            instance_id,
            inputs,
            tool_name="botai_in_map_bounds",
            method_name="in_map_bounds",
            output_key="in_map_bounds",
            cast_bool=True,
        )

    def botai_in_pathing_grid(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._point_scalar(
            instance_id,
            inputs,
            tool_name="botai_in_pathing_grid",
            method_name="in_pathing_grid",
            output_key="in_pathing_grid",
            cast_bool=True,
        )

    def botai_in_placement_grid(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._point_scalar(
            instance_id,
            inputs,
            tool_name="botai_in_placement_grid",
            method_name="in_placement_grid",
            output_key="in_placement_grid",
            cast_bool=True,
        )

    def botai_is_visible(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        return self._point_scalar(
            instance_id,
            inputs,
            tool_name="botai_is_visible",
            method_name="is_visible",
            output_key="is_visible",
            cast_bool=True,
        )

    def botai_read_already_pending(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_already_pending"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit_type = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("unit_type"))
        response = self._invoke(instance_id, bot_ai, "already_pending", unit_type)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "already_pending": response.get("value")}

    def botai_read_enemy_start_locations(
        self, instance_id: str | None, inputs: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        tool_name = "botai_read_enemy_start_locations"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        return {
            "ok": True,
            "tool_name": tool_name,
            "enemy_start_locations": [_serialize_point(x) for x in _to_list(getattr(bot_ai, "enemy_start_locations", []))],
        }

    def botai_read_expansion_locations_dict(
        self, instance_id: str | None, inputs: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        tool_name = "botai_read_expansion_locations_dict"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        raw = getattr(bot_ai, "expansion_locations_dict", {})
        payload: dict[str, Any] = {}
        if isinstance(raw, Mapping):
            for point, resources in raw.items():
                key = str(_serialize_point(point))
                payload[key] = [_serialize_point(item) for item in _to_list(resources)]
        return {"ok": True, "tool_name": tool_name, "expansion_locations_dict": payload}

    def botai_read_expansion_locations_list(
        self, instance_id: str | None, inputs: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        tool_name = "botai_read_expansion_locations_list"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        return {
            "ok": True,
            "tool_name": tool_name,
            "expansion_locations_list": [_serialize_point(x) for x in _to_list(getattr(bot_ai, "expansion_locations_list", []))],
        }

    def botai_read_main_base_ramp(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_main_base_ramp"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        ramp = getattr(bot_ai, "main_base_ramp", None)
        return {
            "ok": True,
            "tool_name": tool_name,
            "ramp_metadata": {
                "top_center": _serialize_point(getattr(ramp, "top_center", None)),
                "bottom_center": _serialize_point(getattr(ramp, "bottom_center", None)),
                "corner_depots": [_serialize_point(x) for x in _to_list(getattr(ramp, "corner_depots", []))],
            },
        }

    def botai_read_owned_expansions(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_owned_expansions"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        raw = getattr(bot_ai, "owned_expansions", {})
        payload: list[dict[str, Any]] = []
        if isinstance(raw, Mapping):
            for location, townhall in raw.items():
                payload.append({"location": _serialize_point(location), "townhall": _serialize_unit(townhall)})
        return {"ok": True, "tool_name": tool_name, "owned_expansions": payload}

    def botai_read_pending_upgrade(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_pending_upgrade"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        upgrade = _resolve_enum("sc2.ids.upgrade_id", "UpgradeId", inputs.get("upgrade_id"))
        response = self._invoke(instance_id, bot_ai, "already_pending_upgrade", upgrade)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "pending_upgrade_progress": response["value"]}

    def botai_read_start_location(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_start_location"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        return {"ok": True, "tool_name": tool_name, "start_location": _serialize_point(getattr(bot_ai, "start_location", None))}

    def botai_read_step_time(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_step_time"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        return {"ok": True, "tool_name": tool_name, "step_time": getattr(bot_ai, "step_time", None)}

    def botai_read_structure_type_build_progress(
        self, instance_id: str | None, inputs: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        tool_name = "botai_read_structure_type_build_progress"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structure_type = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("structure_type"))
        response = self._invoke(instance_id, bot_ai, "structure_type_build_progress", structure_type)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "build_progress": response["value"]}

    def botai_read_tech_requirement_progress(
        self, instance_id: str | None, inputs: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        tool_name = "botai_read_tech_requirement_progress"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        unit_type = _resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("unit_type"))
        response = self._invoke(instance_id, bot_ai, "tech_requirement_progress", unit_type)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        return {"ok": True, "tool_name": tool_name, "tech_requirement_progress": response["value"]}

    def botai_read_time(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_time"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        return {"ok": True, "tool_name": tool_name, "time": getattr(bot_ai, "time", None)}

    def botai_read_time_formatted(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_read_time_formatted"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        return {"ok": True, "tool_name": tool_name, "time_formatted": str(getattr(bot_ai, "time_formatted", ""))}

    def botai_read_units_created_counter(
        self, instance_id: str | None, inputs: Mapping[str, Any]
    ) -> Mapping[str, Any]:
        tool_name = "botai_read_units_created_counter"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        return {"ok": True, "tool_name": tool_name, "units_created_counter": getattr(bot_ai, "units_created", {})}

    def botai_select_build_worker(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "botai_select_build_worker"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        near = _normalize_point(inputs.get("near"))
        force = bool(inputs.get("force", False))
        response = self._invoke(instance_id, bot_ai, "select_build_worker", near, force=force)
        if not response["ok"]:
            return {**response, "tool_name": tool_name}
        selected = response["value"]
        return {"ok": True, "tool_name": tool_name, "selected_worker": _serialize_unit(selected), "worker_tag": getattr(selected, "tag", None) if selected is not None else None}

    # legacy_* query tools
    def legacy_building_find_placement_candidate(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        result = self.botai_find_placement(instance_id, inputs)
        if not result.get("ok"):
            return {**result, "tool_name": "legacy_building_find_placement_candidate"}
        return {
            "ok": True,
            "tool_name": "legacy_building_find_placement_candidate",
            "candidate_position": result.get("position_or_none"),
            "source": "botai.find_placement",
        }

    def legacy_building_read_build_progress(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_building_read_build_progress"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        target_type = _enum_name(_resolve_enum("sc2.ids.unit_typeid", "UnitTypeId", inputs.get("structure_type")))
        rows: list[dict[str, Any]] = []
        for unit in _to_list(getattr(bot_ai, "structures", [])):
            if target_type and _enum_name(getattr(unit, "type_id", None)) != target_type:
                continue
            rows.append({"tag": getattr(unit, "tag", None), "type": _enum_name(getattr(unit, "type_id", None)), "build_progress": getattr(unit, "build_progress", None), "is_ready": bool(getattr(unit, "is_ready", False))})
        return {"ok": True, "tool_name": tool_name, "structures": rows[:30]}

    def legacy_building_read_structure_status(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_building_read_structure_status"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structures = _to_list(getattr(bot_ai, "structures", []))
        return {
            "ok": True,
            "tool_name": tool_name,
            "structure_status": {
                "total": len(structures),
                "ready": sum(1 for u in structures if bool(getattr(u, "is_ready", False))),
                "idle": sum(1 for u in structures if bool(getattr(u, "is_idle", False))),
            },
        }

    def legacy_combat_read_army_overview(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_read_army_overview"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        combat = [u for u in _to_list(getattr(bot_ai, "units", [])) if not bool(getattr(u, "is_worker", False)) and not bool(getattr(u, "is_structure", False))]
        return {
            "ok": True,
            "tool_name": tool_name,
            "army_overview": {"combat_unit_count": len(combat), "sample_units": [_serialize_unit(u) for u in combat[:10]]},
        }

    def legacy_combat_read_enemy_threat_snapshot(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_read_enemy_threat_snapshot"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        enemies = _to_list(getattr(bot_ai, "enemy_units", []))
        return {"ok": True, "tool_name": tool_name, "enemy_threat_snapshot": {"enemy_unit_count": len(enemies), "sample_units": [_serialize_unit(u) for u in enemies[:10]]}}

    def legacy_combat_select_combat_units(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_combat_select_combat_units"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        max_count = max(1, min(int(inputs.get("max_count", 20)), 200))
        include_idle_only = bool(inputs.get("include_idle_only", False))
        units = [u for u in _to_list(getattr(bot_ai, "units", [])) if not bool(getattr(u, "is_worker", False)) and not bool(getattr(u, "is_structure", False))]
        if include_idle_only:
            units = [u for u in units if bool(getattr(u, "is_idle", False))]
        selected = units[:max_count]
        return {"ok": True, "tool_name": tool_name, "selected_unit_tags": [getattr(u, "tag", None) for u in selected], "selected_units": [_serialize_unit(u) for u in selected]}

    def legacy_producer_check_prerequisites(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_producer_check_prerequisites"
        unit_type = inputs.get("unit_type")
        afford = self.botai_can_afford(instance_id, {"item_id": unit_type}).get("can_afford")
        feed = self.botai_can_feed(instance_id, {"unit_type": unit_type}).get("can_feed")
        tech = self.botai_read_tech_requirement_progress(instance_id, {"unit_type": unit_type}).get("tech_requirement_progress")
        return {"ok": True, "tool_name": tool_name, "prerequisites": {"can_afford": bool(afford), "can_feed": bool(feed), "tech_requirement_progress": tech}}

    def legacy_producer_estimate_queue_eta(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_producer_estimate_queue_eta"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        eta = 0.0
        for structure in _to_list(getattr(bot_ai, "structures", [])):
            for order in _to_list(getattr(structure, "orders", [])):
                progress = float(getattr(order, "progress", 0.0) or 0.0)
                eta += max(0.0, 1.0 - progress)
        return {"ok": True, "tool_name": tool_name, "estimated_queue_eta": eta}

    def legacy_producer_read_production_slots(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_producer_read_production_slots"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        structures = [u for u in _to_list(getattr(bot_ai, "structures", [])) if bool(getattr(u, "is_ready", False))]
        idle = sum(1 for u in structures if bool(getattr(u, "is_idle", False)))
        return {"ok": True, "tool_name": tool_name, "production_slots": {"total_ready_slots": len(structures), "idle_slots": idle, "busy_slots": max(0, len(structures) - idle)}}

    def legacy_producer_read_queue_state(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_producer_read_queue_state"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        payload: list[dict[str, Any]] = []
        for structure in _to_list(getattr(bot_ai, "structures", [])):
            orders = _to_list(getattr(structure, "orders", []))
            if not orders:
                continue
            payload.append({"structure_tag": getattr(structure, "tag", None), "queue_length": len(orders), "orders": [_serialize_order(x) for x in orders[:5]]})
        return {"ok": True, "tool_name": tool_name, "queue_state": payload}

    def legacy_worker_read_resource_assignments(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_read_resource_assignments"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        workers = _to_list(getattr(bot_ai, "workers", []))
        stats = {"collecting": 0, "returning": 0, "constructing": 0, "idle": 0}
        for worker in workers:
            if bool(getattr(worker, "is_constructing_scv", False)):
                stats["constructing"] += 1
            elif bool(getattr(worker, "is_returning", False)):
                stats["returning"] += 1
            elif bool(getattr(worker, "is_collecting", False)):
                stats["collecting"] += 1
            elif bool(getattr(worker, "is_idle", False)):
                stats["idle"] += 1
        return {"ok": True, "tool_name": tool_name, "resource_assignments": stats}

    def legacy_worker_read_worker_pool(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_read_worker_pool"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        workers = _to_list(getattr(bot_ai, "workers", []))
        idle = [w for w in workers if bool(getattr(w, "is_idle", False))]
        return {"ok": True, "tool_name": tool_name, "worker_pool": {"total_workers": len(workers), "idle_workers": len(idle), "sample_idle_worker_tags": [getattr(w, "tag", None) for w in idle[:10]]}}

    def legacy_worker_select_idle_worker(self, instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        tool_name = "legacy_worker_select_idle_worker"
        bot_ai, error = self._require_bot_ai(instance_id, tool_name)
        if error:
            return error
        workers = [w for w in _to_list(getattr(bot_ai, "workers", [])) if bool(getattr(w, "is_idle", False))]
        selected = workers[0] if workers else None
        return {"ok": True, "tool_name": tool_name, "selected_worker": _serialize_unit(selected), "worker_tag": getattr(selected, "tag", None) if selected is not None else None}


def build_game_basic_query_handlers(service: GameBasicQueryService | None = None) -> dict[str, ToolHandler]:
    query_service = service or GameBasicQueryService()
    return {
        "botai_can_afford": query_service.botai_can_afford,
        "botai_can_cast": query_service.botai_can_cast,
        "botai_can_feed": query_service.botai_can_feed,
        "botai_can_place_batch": query_service.botai_can_place_batch,
        "botai_can_place_single": query_service.botai_can_place_single,
        "botai_check_alert": query_service.botai_check_alert,
        "botai_find_placement": query_service.botai_find_placement,
        "botai_get_available_abilities": query_service.botai_get_available_abilities,
        "botai_get_next_expansion": query_service.botai_get_next_expansion,
        "botai_get_terrain_height": query_service.botai_get_terrain_height,
        "botai_get_terrain_z_height": query_service.botai_get_terrain_z_height,
        "botai_has_creep": query_service.botai_has_creep,
        "botai_in_map_bounds": query_service.botai_in_map_bounds,
        "botai_in_pathing_grid": query_service.botai_in_pathing_grid,
        "botai_in_placement_grid": query_service.botai_in_placement_grid,
        "botai_is_visible": query_service.botai_is_visible,
        "botai_read_already_pending": query_service.botai_read_already_pending,
        "botai_read_enemy_start_locations": query_service.botai_read_enemy_start_locations,
        "botai_read_expansion_locations_dict": query_service.botai_read_expansion_locations_dict,
        "botai_read_expansion_locations_list": query_service.botai_read_expansion_locations_list,
        "botai_read_main_base_ramp": query_service.botai_read_main_base_ramp,
        "botai_read_owned_expansions": query_service.botai_read_owned_expansions,
        "botai_read_pending_upgrade": query_service.botai_read_pending_upgrade,
        "botai_read_start_location": query_service.botai_read_start_location,
        "botai_read_step_time": query_service.botai_read_step_time,
        "botai_read_structure_type_build_progress": query_service.botai_read_structure_type_build_progress,
        "botai_read_tech_requirement_progress": query_service.botai_read_tech_requirement_progress,
        "botai_read_time": query_service.botai_read_time,
        "botai_read_time_formatted": query_service.botai_read_time_formatted,
        "botai_read_units_created_counter": query_service.botai_read_units_created_counter,
        "botai_select_build_worker": query_service.botai_select_build_worker,
        "legacy_building_find_placement_candidate": query_service.legacy_building_find_placement_candidate,
        "legacy_building_read_build_progress": query_service.legacy_building_read_build_progress,
        "legacy_building_read_structure_status": query_service.legacy_building_read_structure_status,
        "legacy_combat_read_army_overview": query_service.legacy_combat_read_army_overview,
        "legacy_combat_read_enemy_threat_snapshot": query_service.legacy_combat_read_enemy_threat_snapshot,
        "legacy_combat_select_combat_units": query_service.legacy_combat_select_combat_units,
        "legacy_producer_check_prerequisites": query_service.legacy_producer_check_prerequisites,
        "legacy_producer_estimate_queue_eta": query_service.legacy_producer_estimate_queue_eta,
        "legacy_producer_read_production_slots": query_service.legacy_producer_read_production_slots,
        "legacy_producer_read_queue_state": query_service.legacy_producer_read_queue_state,
        "legacy_worker_read_resource_assignments": query_service.legacy_worker_read_resource_assignments,
        "legacy_worker_read_worker_pool": query_service.legacy_worker_read_worker_pool,
        "legacy_worker_select_idle_worker": query_service.legacy_worker_select_idle_worker,
    }
