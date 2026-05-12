from __future__ import annotations

import asyncio
import argparse
import inspect
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from .client import DBConfig, load_db_config

_ABSENT_MARKERS = {
    "",
    "not found",
    "none",
    "n/a",
    "unknown",
    "no ability found",
    "no upgrade found",
}

_ATTACK_DISPLAY_MAP = {
    "targets": "Targets",
    "damage": "Damage",
    "dps": "DPS",
    "cooldown": "Cooldown",
    "bonus": "Bonus",
    "bonus_dps": "Bonus DPS",
    "range": "Range",
}

_UNIT_STATS_DISPLAY_MAP = {
    "defense": "Defense",
    "attributes": "Attributes",
    "sight": "Sight",
    "speed": "Speed",
    "cargo_size": "Cargo size",
}


@dataclass(frozen=True)
class UnitKnowledgeRecord:
    unit_id: str
    name: str
    race: str
    source_file: str
    unit_type: str | None
    description: str | None
    built_from: str | None
    requirements: tuple[str, ...]
    hotkey: str | None
    ability: str | None
    upgrade: str | None
    strong_against: tuple[str, ...]
    weak_against: tuple[str, ...]
    cost_mineral: int | None
    cost_vespene: int | None
    cost_game_time: float | None
    cost_supply: int | None
    attack_items: tuple[tuple[str, str], ...]
    unit_stats_items: tuple[tuple[str, str], ...]
    competitive_usage_items: tuple[tuple[str, str], ...]
    raw_json: str
    document_text: str

    def to_node_properties(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "unit_id": self.unit_id,
            "name": self.name,
            "race": self.race,
            "source_file": self.source_file,
            "type": self.unit_type,
            "description": self.description,
            "built_from": self.built_from,
            "requirements": list(self.requirements),
            "hotkey": self.hotkey,
            "ability": self.ability,
            "upgrade": self.upgrade,
            "strong_against": list(self.strong_against),
            "weak_against": list(self.weak_against),
            "cost_mineral": self.cost_mineral,
            "cost_vespene": self.cost_vespene,
            "cost_game_time": self.cost_game_time,
            "cost_supply": self.cost_supply,
            "raw_json": self.raw_json,
            "document_text": self.document_text,
        }
        for key, value in self.attack_items:
            payload[f"attack_{_slugify_key(key)}"] = value
        for key, value in self.unit_stats_items:
            payload[f"unit_stats_{_slugify_key(key)}"] = value
        for key, value in self.competitive_usage_items:
            payload[f"competitive_usage_{_slugify_key(key)}"] = value
        return {key: value for key, value in payload.items() if value is not None}


class StaticKnowledgeNeo4jStore:
    def __init__(self, config: DBConfig) -> None:
        self.config = config
        self._driver: Any | None = None
        self._async_driver: Any | None = None

    @classmethod
    def from_json(cls, config_path: str | Path | None = None) -> "StaticKnowledgeNeo4jStore":
        return cls(load_db_config(config_path))

    @property
    def connected(self) -> bool:
        return self._driver is not None

    @property
    def async_connected(self) -> bool:
        return self._async_driver is not None

    def connect(self) -> dict[str, Any]:
        graph_database = _import_graph_database()
        driver = graph_database.driver(
            self.config.resolve_uri(),
            **_build_driver_kwargs(self.config),
        )
        driver.verify_connectivity()
        self._driver = driver
        return {
            "connected": True,
            "uri": self.config.resolve_uri(),
            "database": self.config.resolve_database(),
            "username": self.config.resolve_username(),
        }

    async def connect_async(self) -> dict[str, Any]:
        if self._async_driver is not None:
            return {
                "connected": True,
                "uri": self.config.resolve_uri(),
                "database": self.config.resolve_database(),
                "username": self.config.resolve_username(),
            }
        try:
            async_graph_database = _import_async_graph_database()
        except Exception:
            return await asyncio.to_thread(self.connect)

        driver = async_graph_database.driver(
            self.config.resolve_uri(),
            **_build_driver_kwargs(self.config),
        )
        verify_result = driver.verify_connectivity()
        if inspect.isawaitable(verify_result):
            await verify_result
        self._async_driver = driver
        return {
            "connected": True,
            "uri": self.config.resolve_uri(),
            "database": self.config.resolve_database(),
            "username": self.config.resolve_username(),
        }

    def close(self) -> None:
        if self._driver is not None:
            self._driver.close()
            self._driver = None
        if self._async_driver is not None:
            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                asyncio.run(self._async_driver.close())
            else:
                loop.create_task(self._async_driver.close())
            self._async_driver = None

    async def close_async(self) -> None:
        if self._async_driver is not None:
            close_result = self._async_driver.close()
            if inspect.isawaitable(close_result):
                await close_result
            self._async_driver = None
        if self._driver is not None:
            await asyncio.to_thread(self._driver.close)
            self._driver = None

    def ingest_directory(self, data_dir: str | Path, clear_existing: bool = False) -> dict[str, Any]:
        records = load_unit_knowledge_records(data_dir)
        if not records:
            return {
                "ingested_units": 0,
                "files_scanned": 0,
                "cleared_existing": bool(clear_existing),
            }
        self._ensure_connected()
        assert self._driver is not None

        with self._driver.session(database=self.config.resolve_database()) as session:
            self._ensure_schema(session)
            if clear_existing:
                session.run("MATCH (u:UnitKnowledge) DETACH DELETE u")

            for record in records:
                _session_execute_write(session, self._upsert_record_tx, record)

        return {
            "ingested_units": len(records),
            "files_scanned": len(records),
            "cleared_existing": bool(clear_existing),
            "sample_unit_id": records[0].unit_id,
        }

    def query_unit_profile(self, unit_name: str, race: str | None = None) -> dict[str, Any] | None:
        self._ensure_connected()
        assert self._driver is not None
        with self._driver.session(database=self.config.resolve_database()) as session:
            result = _session_execute_read(session, self._query_unit_profile_tx, unit_name, race)
        return result

    async def query_unit_profile_async(self, unit_name: str, race: str | None = None) -> dict[str, Any] | None:
        await self._ensure_connected_async()
        if self._async_driver is None:
            return await asyncio.to_thread(self.query_unit_profile, unit_name, race)
        async with self._async_driver.session(database=self.config.resolve_database()) as session:
            cursor = await session.run(
                "MATCH (u:UnitKnowledge) "
                "WHERE toLower(u.name) = toLower($unit_name) "
                "  AND ($race IS NULL OR toLower(u.race) = toLower($race)) "
                "OPTIONAL MATCH (u)-[:STRONG_AGAINST]->(s:UnitAlias) "
                "WITH u, collect(DISTINCT s.name) AS strong_against "
                "OPTIONAL MATCH (u)-[:WEAK_AGAINST]->(w:UnitAlias) "
                "WITH u, strong_against, collect(DISTINCT w.name) AS weak_against "
                "OPTIONAL MATCH (u)-[:REQUIRES]->(r:Requirement) "
                "RETURN u{.*} AS unit, strong_against, weak_against, collect(DISTINCT r.name) AS requirements "
                "LIMIT 1",
                unit_name=unit_name,
                race=race,
            )
            row = await cursor.single()
            if row is None:
                return None
            return {
                "unit": _to_json_safe(dict(row["unit"])),
                "strong_against": [item for item in _to_json_safe(row["strong_against"]) if item],
                "weak_against": [item for item in _to_json_safe(row["weak_against"]) if item],
                "requirements": [item for item in _to_json_safe(row["requirements"]) if item],
            }

    def query_unit_counters(self, unit_name: str, race: str | None = None) -> dict[str, Any] | None:
        profile = self.query_unit_profile(unit_name=unit_name, race=race)
        if profile is None:
            return None
        return {
            "unit_name": profile["unit"]["name"],
            "race": profile["unit"]["race"],
            "strong_against": profile.get("strong_against", []),
            "weak_against": profile.get("weak_against", []),
        }

    async def query_unit_counters_async(self, unit_name: str, race: str | None = None) -> dict[str, Any] | None:
        profile = await self.query_unit_profile_async(unit_name=unit_name, race=race)
        if profile is None:
            return None
        return {
            "unit_name": profile["unit"]["name"],
            "race": profile["unit"]["race"],
            "strong_against": profile.get("strong_against", []),
            "weak_against": profile.get("weak_against", []),
        }

    def query_unit_core_fields(self, unit_name: str, race: str | None = None) -> dict[str, Any] | None:
        profile = self.query_unit_profile(unit_name=unit_name, race=race)
        if profile is None:
            return None

        unit = profile.get("unit", {})
        if not isinstance(unit, Mapping):
            return None

        cost = {
            "mineral": unit.get("cost_mineral"),
            "vespene": unit.get("cost_vespene"),
            "game_time": unit.get("cost_game_time"),
            "supply": unit.get("cost_supply"),
        }

        return {
            "unit_name": unit.get("name"),
            "race": unit.get("race"),
            "Cost": cost,
            "Attack": _extract_prefixed_mapping(unit, "attack_", _ATTACK_DISPLAY_MAP),
            "Unit stats": _extract_prefixed_mapping(unit, "unit_stats_", _UNIT_STATS_DISPLAY_MAP),
            "Strong against": _normalize_text_list(profile.get("strong_against")),
            "Weak against": _normalize_text_list(profile.get("weak_against")),
            "Ability": _normalize_optional_text(unit.get("ability")),
            "Upgrade": _normalize_optional_text(unit.get("upgrade")),
        }

    async def query_unit_core_fields_async(self, unit_name: str, race: str | None = None) -> dict[str, Any] | None:
        profile = await self.query_unit_profile_async(unit_name=unit_name, race=race)
        if profile is None:
            return None

        unit = profile.get("unit", {})
        if not isinstance(unit, Mapping):
            return None

        cost = {
            "mineral": unit.get("cost_mineral"),
            "vespene": unit.get("cost_vespene"),
            "game_time": unit.get("cost_game_time"),
            "supply": unit.get("cost_supply"),
        }

        return {
            "unit_name": unit.get("name"),
            "race": unit.get("race"),
            "Cost": cost,
            "Attack": _extract_prefixed_mapping(unit, "attack_", _ATTACK_DISPLAY_MAP),
            "Unit stats": _extract_prefixed_mapping(unit, "unit_stats_", _UNIT_STATS_DISPLAY_MAP),
            "Strong against": _normalize_text_list(profile.get("strong_against")),
            "Weak against": _normalize_text_list(profile.get("weak_against")),
            "Ability": _normalize_optional_text(unit.get("ability")),
            "Upgrade": _normalize_optional_text(unit.get("upgrade")),
        }

    def search_unit_knowledge(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 20))
        self._ensure_connected()
        assert self._driver is not None

        with self._driver.session(database=self.config.resolve_database()) as session:
            try:
                return _session_execute_read(session, self._search_fulltext_tx, query, safe_limit)
            except Exception:
                return _session_execute_read(session, self._search_fallback_tx, query, safe_limit)

    async def search_unit_knowledge_async(self, query: str, limit: int = 5) -> list[dict[str, Any]]:
        safe_limit = max(1, min(int(limit), 20))
        await self._ensure_connected_async()
        if self._async_driver is None:
            return await asyncio.to_thread(self.search_unit_knowledge, query, safe_limit)
        async with self._async_driver.session(database=self.config.resolve_database()) as session:
            try:
                cursor = await session.run(
                    "CALL db.index.fulltext.queryNodes('unit_knowledge_fulltext', $query) "
                    "YIELD node, score "
                    "RETURN node{.*} AS unit, score "
                    "ORDER BY score DESC "
                    "LIMIT $limit",
                    query=query,
                    limit=safe_limit,
                )
                rows = await cursor.data()
            except Exception:
                cursor = await session.run(
                    "MATCH (u:UnitKnowledge) "
                    "WHERE toLower(u.name) CONTAINS toLower($query) "
                    "   OR toLower(u.document_text) CONTAINS toLower($query) "
                    "RETURN u{.*} AS unit, 0.0 AS score "
                    "LIMIT $limit",
                    query=query,
                    limit=safe_limit,
                )
                rows = await cursor.data()

        return [
            {
                "unit": _to_json_safe(dict(row["unit"])),
                "score": float(row.get("score", 0.0)),
            }
            for row in rows
        ]

    def _ensure_connected(self) -> None:
        if not self.connected:
            self.connect()

    async def _ensure_connected_async(self) -> None:
        if self._async_driver is not None or self._driver is not None:
            return
        await self.connect_async()

    @staticmethod
    def _ensure_schema(session: Any) -> None:
        session.run(
            "CREATE CONSTRAINT unit_knowledge_unit_id IF NOT EXISTS "
            "FOR (u:UnitKnowledge) REQUIRE u.unit_id IS UNIQUE"
        )
        session.run("CREATE INDEX unit_knowledge_name IF NOT EXISTS FOR (u:UnitKnowledge) ON (u.name)")
        session.run("CREATE INDEX unit_knowledge_race IF NOT EXISTS FOR (u:UnitKnowledge) ON (u.race)")

        fulltext_query = (
            "CREATE FULLTEXT INDEX unit_knowledge_fulltext IF NOT EXISTS "
            "FOR (u:UnitKnowledge) ON EACH [u.name, u.description, u.document_text]"
        )
        try:
            session.run(fulltext_query)
        except Exception:
            session.run(
                "CALL db.index.fulltext.createNodeIndex("
                "'unit_knowledge_fulltext', ['UnitKnowledge'], ['name', 'description', 'document_text'])"
            )

    @staticmethod
    def _upsert_record_tx(tx: Any, record: UnitKnowledgeRecord) -> None:
        tx.run(
            "MERGE (u:UnitKnowledge {unit_id: $unit_id}) "
            "SET u += $props, u.updated_at = datetime()",
            unit_id=record.unit_id,
            props=record.to_node_properties(),
        )
        tx.run(
            "MATCH (u:UnitKnowledge {unit_id: $unit_id}) "
            "OPTIONAL MATCH (u)-[r:BUILT_FROM|REQUIRES|STRONG_AGAINST|WEAK_AGAINST|BELONGS_TO_RACE]->() "
            "DELETE r",
            unit_id=record.unit_id,
        )
        tx.run(
            "MERGE (r:Race {name: $race}) "
            "WITH r "
            "MATCH (u:UnitKnowledge {unit_id: $unit_id}) "
            "MERGE (u)-[:BELONGS_TO_RACE]->(r)",
            race=record.race,
            unit_id=record.unit_id,
        )
        if record.built_from:
            tx.run(
                "MERGE (s:Structure {name: $name}) "
                "WITH s "
                "MATCH (u:UnitKnowledge {unit_id: $unit_id}) "
                "MERGE (u)-[:BUILT_FROM]->(s)",
                name=record.built_from,
                unit_id=record.unit_id,
            )
        for requirement in record.requirements:
            tx.run(
                "MERGE (r:Requirement {name: $name}) "
                "WITH r "
                "MATCH (u:UnitKnowledge {unit_id: $unit_id}) "
                "MERGE (u)-[:REQUIRES]->(r)",
                name=requirement,
                unit_id=record.unit_id,
            )
        for target in record.strong_against:
            tx.run(
                "MERGE (a:UnitAlias {name: $name}) "
                "WITH a "
                "MATCH (u:UnitKnowledge {unit_id: $unit_id}) "
                "MERGE (u)-[:STRONG_AGAINST]->(a)",
                name=target,
                unit_id=record.unit_id,
            )
        for target in record.weak_against:
            tx.run(
                "MERGE (a:UnitAlias {name: $name}) "
                "WITH a "
                "MATCH (u:UnitKnowledge {unit_id: $unit_id}) "
                "MERGE (u)-[:WEAK_AGAINST]->(a)",
                name=target,
                unit_id=record.unit_id,
            )

    @staticmethod
    def _query_unit_profile_tx(tx: Any, unit_name: str, race: str | None) -> dict[str, Any] | None:
        row = tx.run(
            "MATCH (u:UnitKnowledge) "
            "WHERE toLower(u.name) = toLower($unit_name) "
            "  AND ($race IS NULL OR toLower(u.race) = toLower($race)) "
            "OPTIONAL MATCH (u)-[:STRONG_AGAINST]->(s:UnitAlias) "
            "WITH u, collect(DISTINCT s.name) AS strong_against "
            "OPTIONAL MATCH (u)-[:WEAK_AGAINST]->(w:UnitAlias) "
            "WITH u, strong_against, collect(DISTINCT w.name) AS weak_against "
            "OPTIONAL MATCH (u)-[:REQUIRES]->(r:Requirement) "
            "RETURN u{.*} AS unit, strong_against, weak_against, collect(DISTINCT r.name) AS requirements "
            "LIMIT 1",
            unit_name=unit_name,
            race=race,
        ).single()
        if row is None:
            return None
        return {
            "unit": _to_json_safe(dict(row["unit"])),
            "strong_against": [item for item in _to_json_safe(row["strong_against"]) if item],
            "weak_against": [item for item in _to_json_safe(row["weak_against"]) if item],
            "requirements": [item for item in _to_json_safe(row["requirements"]) if item],
        }

    @staticmethod
    def _search_fulltext_tx(tx: Any, query: str, limit: int) -> list[dict[str, Any]]:
        rows = tx.run(
            "CALL db.index.fulltext.queryNodes('unit_knowledge_fulltext', $query) "
            "YIELD node, score "
            "RETURN node{.*} AS unit, score "
            "ORDER BY score DESC "
            "LIMIT $limit",
            query=query,
            limit=limit,
        )
        return [
            {
                "unit": _to_json_safe(dict(row["unit"])),
                "score": float(row["score"]),
            }
            for row in rows
        ]

    @staticmethod
    def _search_fallback_tx(tx: Any, query: str, limit: int) -> list[dict[str, Any]]:
        rows = tx.run(
            "MATCH (u:UnitKnowledge) "
            "WHERE toLower(u.name) CONTAINS toLower($query) "
            "   OR toLower(u.document_text) CONTAINS toLower($query) "
            "RETURN u{.*} AS unit, 0.0 AS score "
            "LIMIT $limit",
            query=query,
            limit=limit,
        )
        return [
            {
                "unit": _to_json_safe(dict(row["unit"])),
                "score": 0.0,
            }
            for row in rows
        ]


def parse_unit_knowledge_file(path: str | Path) -> UnitKnowledgeRecord:
    file_path = Path(path)
    payload = _load_json_object(file_path)
    race, unit_name = _infer_race_and_unit_name(file_path.stem)
    unit_id = f"{race.lower()}::{_slugify_key(unit_name)}"

    attack = _normalize_mapping(payload.get("Attack"))
    unit_stats = _normalize_mapping(payload.get("Unit stats"))
    competitive_usage = _normalize_mapping(payload.get("Competitive Usage"))

    built_from = _normalize_optional_text(payload.get("Built From"))
    requirements = _normalize_requirement_list(payload.get("Requirements"))
    strong_against = _normalize_text_list(payload.get("Strong against"))
    weak_against = _normalize_text_list(payload.get("Weak against"))

    cost = payload.get("Cost", {})
    if not isinstance(cost, Mapping):
        cost = {}

    description = _normalize_optional_text(payload.get("Description"))
    unit_type = _normalize_optional_text(payload.get("Type"))
    hotkey = _normalize_optional_text(payload.get("Hotkey"))
    ability = _normalize_optional_text(payload.get("Ability"))
    upgrade = _normalize_optional_text(payload.get("Upgrade"))

    doc_text = _build_document_text(
        unit_name=unit_name,
        race=race,
        unit_type=unit_type,
        description=description,
        built_from=built_from,
        requirements=requirements,
        attack=attack,
        unit_stats=unit_stats,
        strong_against=strong_against,
        weak_against=weak_against,
        competitive_usage=competitive_usage,
    )

    return UnitKnowledgeRecord(
        unit_id=unit_id,
        name=unit_name,
        race=race,
        source_file=file_path.name,
        unit_type=unit_type,
        description=description,
        built_from=built_from,
        requirements=requirements,
        hotkey=hotkey,
        ability=ability,
        upgrade=upgrade,
        strong_against=strong_against,
        weak_against=weak_against,
        cost_mineral=_coerce_optional_int(cost.get("mineral")),
        cost_vespene=_coerce_optional_int(cost.get("vespene")),
        cost_game_time=_coerce_optional_float(cost.get("game_time")),
        cost_supply=_coerce_optional_int(cost.get("supply")),
        attack_items=tuple(attack.items()),
        unit_stats_items=tuple(unit_stats.items()),
        competitive_usage_items=tuple(competitive_usage.items()),
        raw_json=json.dumps(payload, ensure_ascii=False),
        document_text=doc_text,
    )


def load_unit_knowledge_records(data_dir: str | Path) -> list[UnitKnowledgeRecord]:
    directory = Path(data_dir)
    if not directory.exists():
        raise FileNotFoundError(f"data directory not found: {directory}")
    records = [parse_unit_knowledge_file(path) for path in sorted(directory.glob("*.json"))]
    return records


def ingest_static_knowledge_from_directory(
    data_dir: str | Path,
    config_path: str | Path | None = None,
    clear_existing: bool = False,
) -> dict[str, Any]:
    store = StaticKnowledgeNeo4jStore.from_json(config_path)
    try:
        store.connect()
        return store.ingest_directory(data_dir=data_dir, clear_existing=clear_existing)
    finally:
        store.close()


def _session_execute_write(session: Any, fn: Any, *args: Any) -> Any:
    execute_write = getattr(session, "execute_write", None)
    if callable(execute_write):
        return execute_write(fn, *args)
    write_transaction = getattr(session, "write_transaction")
    return write_transaction(fn, *args)


def _session_execute_read(session: Any, fn: Any, *args: Any) -> Any:
    execute_read = getattr(session, "execute_read", None)
    if callable(execute_read):
        return execute_read(fn, *args)
    read_transaction = getattr(session, "read_transaction")
    return read_transaction(fn, *args)


def _import_graph_database() -> Any:
    try:
        from neo4j import GraphDatabase  # type: ignore
    except Exception as exc:
        raise RuntimeError(
            "neo4j python driver not available. Use `conda run -n LLM ...` or install neo4j package first."
        ) from exc
    return GraphDatabase


def _import_async_graph_database() -> Any:
    try:
        from neo4j import AsyncGraphDatabase  # type: ignore
    except Exception as exc:
        raise RuntimeError(
            "neo4j async python driver not available. Use `conda run -n LLM ...` or install neo4j package first."
        ) from exc
    return AsyncGraphDatabase


def _build_driver_kwargs(config: DBConfig) -> dict[str, Any]:
    return {
        "auth": (config.resolve_username(), config.resolve_password()),
        "encrypted": config.encrypted,
        "max_connection_pool_size": config.max_connection_pool_size,
    }


def _infer_race_and_unit_name(stem: str) -> tuple[str, str]:
    if "_" not in stem:
        return "Unknown", stem.strip()
    race, name = stem.split("_", 1)
    race_clean = race.strip().title() or "Unknown"
    name_clean = name.strip()
    return race_clean, name_clean


def _normalize_mapping(raw: Any) -> dict[str, str]:
    if not isinstance(raw, Mapping):
        return {}
    normalized: dict[str, str] = {}
    for key, value in raw.items():
        key_text = str(key).strip()
        if not key_text:
            continue
        value_text = _normalize_optional_text(value)
        if value_text is not None:
            normalized[key_text] = value_text
    return normalized


def _normalize_optional_text(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if text.lower() in _ABSENT_MARKERS:
        return None
    return text if text else None


def _normalize_requirement_list(raw: Any) -> tuple[str, ...]:
    normalized = _normalize_optional_text(raw)
    if not normalized:
        return ()
    parts = [part.strip() for part in re.split(r"[;,/]", normalized) if part.strip()]
    if parts:
        return tuple(dict.fromkeys(parts))
    return (normalized,)


def _normalize_text_list(raw: Any) -> tuple[str, ...]:
    if not isinstance(raw, list):
        text = _normalize_optional_text(raw)
        return (text,) if text else ()
    values: list[str] = []
    for item in raw:
        value = _normalize_optional_text(item)
        if value:
            values.append(value)
    return tuple(dict.fromkeys(values))


def _extract_prefixed_mapping(
    payload: Mapping[str, Any],
    prefix: str,
    display_map: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key in sorted(payload.keys()):
        if not isinstance(key, str) or not key.startswith(prefix):
            continue
        value = payload.get(key)
        if value is None:
            continue
        raw_key = key[len(prefix) :]
        display_key = raw_key
        if display_map and raw_key in display_map:
            display_key = display_map[raw_key]
        else:
            display_key = raw_key.replace("_", " ").title()
        result[display_key] = value
    return result


def _coerce_optional_int(raw: Any) -> int | None:
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _coerce_optional_float(raw: Any) -> float | None:
    if raw is None:
        return None
    try:
        return float(raw)
    except (TypeError, ValueError):
        return None


def _slugify_key(value: str) -> str:
    lowered = value.lower()
    return re.sub(r"[^a-z0-9]+", "_", lowered).strip("_")


def _load_json_object(path: Path) -> dict[str, Any]:
    with path.open("r", encoding="utf-8") as stream:
        payload = json.load(stream)
    if not isinstance(payload, dict):
        raise TypeError(f"JSON root must be object: {path}")
    return payload


def _format_section(title: str, entries: Iterable[tuple[str, str]]) -> str:
    pairs = [f"{key}: {value}" for key, value in entries]
    if not pairs:
        return ""
    return f"{title}: " + " | ".join(pairs)


def _to_json_safe(value: Any) -> Any:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, Mapping):
        return {str(key): _to_json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple, set)):
        return [_to_json_safe(item) for item in value]
    return str(value)


def _build_document_text(
    *,
    unit_name: str,
    race: str,
    unit_type: str | None,
    description: str | None,
    built_from: str | None,
    requirements: tuple[str, ...],
    attack: Mapping[str, str],
    unit_stats: Mapping[str, str],
    strong_against: tuple[str, ...],
    weak_against: tuple[str, ...],
    competitive_usage: Mapping[str, str],
) -> str:
    sections = [
        f"Unit: {unit_name}",
        f"Race: {race}",
        f"Type: {unit_type or 'Unknown'}",
    ]
    if description:
        sections.append(f"Description: {description}")
    if built_from:
        sections.append(f"Built From: {built_from}")
    if requirements:
        sections.append(f"Requirements: {', '.join(requirements)}")
    if strong_against:
        sections.append(f"Strong Against: {', '.join(strong_against)}")
    if weak_against:
        sections.append(f"Weak Against: {', '.join(weak_against)}")
    attack_section = _format_section("Attack", attack.items())
    if attack_section:
        sections.append(attack_section)
    stats_section = _format_section("Unit Stats", unit_stats.items())
    if stats_section:
        sections.append(stats_section)
    usage_section = _format_section("Competitive Usage", competitive_usage.items())
    if usage_section:
        sections.append(usage_section)
    return "\n".join(sections)


def _run_cli() -> int:
    parser = argparse.ArgumentParser(description="Import static unit JSON knowledge into Neo4j.")
    parser.add_argument("--data-dir", default="data", help="Directory containing unit JSON files.")
    parser.add_argument("--config", default=None, help="Optional DB config JSON path.")
    parser.add_argument("--clear-existing", action="store_true", help="Delete existing UnitKnowledge nodes first.")
    parser.add_argument("--dry-run", action="store_true", help="Parse files only, do not connect to Neo4j.")
    parser.add_argument("--sample-unit", default="Protoss_Zealot.json", help="Sample JSON filename to display.")
    parser.add_argument("--verify-unit-name", default="", help="Optional unit name to verify after ingestion.")
    parser.add_argument("--verify-race", default="", help="Optional race filter for verify query.")
    args = parser.parse_args()

    try:
        sample_path = Path(args.data_dir) / args.sample_unit
        sample = parse_unit_knowledge_file(sample_path)
        records = load_unit_knowledge_records(args.data_dir)
        report: dict[str, Any] = {
            "ok": True,
            "mode": "dry_run" if args.dry_run else "ingest",
            "files_scanned": len(records),
            "sample": {
                "source_file": sample.source_file,
                "unit_id": sample.unit_id,
                "race": sample.race,
                "name": sample.name,
                "strong_against_count": len(sample.strong_against),
                "weak_against_count": len(sample.weak_against),
            },
        }
        if args.dry_run:
            print(json.dumps(report, ensure_ascii=False, indent=2))
            return 0

        store = StaticKnowledgeNeo4jStore.from_json(args.config)
        try:
            store.connect()
            ingest_result = store.ingest_directory(
                data_dir=args.data_dir,
                clear_existing=args.clear_existing,
            )
            report["ingest_result"] = ingest_result

            verify_name = args.verify_unit_name.strip()
            verify_race = args.verify_race.strip() or None
            if verify_name:
                report["verify_result"] = store.query_unit_profile(unit_name=verify_name, race=verify_race)
        finally:
            store.close()

        print(json.dumps(report, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(
            json.dumps(
                {
                    "ok": False,
                    "error": f"{type(exc).__name__}: {exc}",
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 1


if __name__ == "__main__":
    raise SystemExit(_run_cli())
