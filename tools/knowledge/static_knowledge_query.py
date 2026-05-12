from __future__ import annotations

import asyncio
from typing import Any, Mapping

from infra.db.static_knowledge_store import StaticKnowledgeNeo4jStore
from tools.executor import ToolHandler


class StaticKnowledgeQueryService:
    def __init__(self, store: StaticKnowledgeNeo4jStore | None = None) -> None:
        self._store = store or StaticKnowledgeNeo4jStore.from_json()
        self._connected = False

    def ensure_connected(self) -> None:
        if not self._connected:
            self._store.connect()
            self._connected = True

    async def ensure_connected_async(self) -> None:
        if not self._connected:
            connect_async = getattr(self._store, "connect_async", None)
            if callable(connect_async):
                await connect_async()
            else:
                await asyncio.to_thread(self._store.connect)
            self._connected = True

    def close(self) -> None:
        self._store.close()
        self._connected = False

    async def close_async(self) -> None:
        close_async = getattr(self._store, "close_async", None)
        if callable(close_async):
            await close_async()
        else:
            await asyncio.to_thread(self._store.close)
        self._connected = False

    def query_unit_profile(self, unit_name: str, race: str | None = None) -> Mapping[str, Any]:
        self.ensure_connected()
        payload = self._store.query_unit_profile(unit_name=unit_name, race=race)
        return {
            "ok": payload is not None,
            "result": payload,
        }

    async def query_unit_profile_async(self, unit_name: str, race: str | None = None) -> Mapping[str, Any]:
        await self.ensure_connected_async()
        query_async = getattr(self._store, "query_unit_profile_async", None)
        if callable(query_async):
            payload = await query_async(unit_name=unit_name, race=race)
        else:
            payload = await asyncio.to_thread(self._store.query_unit_profile, unit_name, race)
        return {
            "ok": payload is not None,
            "result": payload,
        }

    def query_unit_counters(self, unit_name: str, race: str | None = None) -> Mapping[str, Any]:
        self.ensure_connected()
        payload = self._store.query_unit_counters(unit_name=unit_name, race=race)
        return {
            "ok": payload is not None,
            "result": payload,
        }

    async def query_unit_counters_async(self, unit_name: str, race: str | None = None) -> Mapping[str, Any]:
        await self.ensure_connected_async()
        query_async = getattr(self._store, "query_unit_counters_async", None)
        if callable(query_async):
            payload = await query_async(unit_name=unit_name, race=race)
        else:
            payload = await asyncio.to_thread(self._store.query_unit_counters, unit_name, race)
        return {
            "ok": payload is not None,
            "result": payload,
        }

    def query_unit_core_fields(self, unit_name: str, race: str | None = None) -> Mapping[str, Any]:
        self.ensure_connected()
        payload = self._store.query_unit_core_fields(unit_name=unit_name, race=race)
        return {
            "ok": payload is not None,
            "result": payload,
        }

    async def query_unit_core_fields_async(self, unit_name: str, race: str | None = None) -> Mapping[str, Any]:
        await self.ensure_connected_async()
        query_async = getattr(self._store, "query_unit_core_fields_async", None)
        if callable(query_async):
            payload = await query_async(unit_name=unit_name, race=race)
        else:
            payload = await asyncio.to_thread(self._store.query_unit_core_fields, unit_name, race)
        return {
            "ok": payload is not None,
            "result": payload,
        }

    def search_unit_knowledge(self, query: str, limit: int = 5) -> Mapping[str, Any]:
        self.ensure_connected()
        results = self._store.search_unit_knowledge(query=query, limit=limit)
        return {
            "ok": True,
            "hits": results,
            "count": len(results),
        }

    async def search_unit_knowledge_async(self, query: str, limit: int = 5) -> Mapping[str, Any]:
        await self.ensure_connected_async()
        search_async = getattr(self._store, "search_unit_knowledge_async", None)
        if callable(search_async):
            results = await search_async(query=query, limit=limit)
        else:
            results = await asyncio.to_thread(self._store.search_unit_knowledge, query, limit)
        return {
            "ok": True,
            "hits": results,
            "count": len(results),
        }


def build_static_knowledge_handlers(
    service: StaticKnowledgeQueryService | None = None,
) -> dict[str, ToolHandler]:
    query_service = service or StaticKnowledgeQueryService()

    async def _profile_handler(instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        unit_name = str(inputs.get("unit_name", "")).strip()
        if not unit_name:
            return {"ok": False, "error": "unit_name is required"}
        race_raw = inputs.get("race")
        race = str(race_raw).strip() if isinstance(race_raw, str) and race_raw.strip() else None
        return await query_service.query_unit_profile_async(unit_name=unit_name, race=race)

    async def _counter_handler(instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        unit_name = str(inputs.get("unit_name", "")).strip()
        if not unit_name:
            return {"ok": False, "error": "unit_name is required"}
        race_raw = inputs.get("race")
        race = str(race_raw).strip() if isinstance(race_raw, str) and race_raw.strip() else None
        return await query_service.query_unit_counters_async(unit_name=unit_name, race=race)

    async def _search_handler(instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        query = str(inputs.get("query", "")).strip()
        if not query:
            return {"ok": False, "error": "query is required"}
        limit_raw = inputs.get("limit", 5)
        try:
            limit = int(limit_raw)
        except (TypeError, ValueError):
            limit = 5
        return await query_service.search_unit_knowledge_async(query=query, limit=limit)

    async def _core_fields_handler(instance_id: str | None, inputs: Mapping[str, Any]) -> Mapping[str, Any]:
        unit_name = str(inputs.get("unit_name", "")).strip()
        if not unit_name:
            return {"ok": False, "error": "unit_name is required"}
        race_raw = inputs.get("race")
        race = str(race_raw).strip() if isinstance(race_raw, str) and race_raw.strip() else None
        return await query_service.query_unit_core_fields_async(unit_name=unit_name, race=race)

    return {
        "knowledge_query_unit_profile": _profile_handler,
        "knowledge_query_unit_counters": _counter_handler,
        "knowledge_query_unit_core_fields": _core_fields_handler,
        "knowledge_search_unit_knowledge": _search_handler,
    }
