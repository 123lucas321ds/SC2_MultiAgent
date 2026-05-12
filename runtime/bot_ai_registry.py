from __future__ import annotations

from threading import RLock
from typing import Any


class BotAIRegistry:
    """Instance-scoped BotAI object registry."""

    _lock = RLock()
    _items: dict[str, Any] = {}
    _loops: dict[str, Any] = {}

    @classmethod
    def bind(cls, instance_id: str, bot_ai: Any, loop: Any | None = None) -> None:
        with cls._lock:
            key = str(instance_id)
            cls._items[key] = bot_ai
            cls._loops[key] = loop
            try:
                setattr(bot_ai, "_sc2_02_event_loop", loop)
            except Exception:
                # Best-effort metadata attachment; ignore immutable objects.
                pass

    @classmethod
    def get(cls, instance_id: str | None) -> Any | None:
        if not instance_id:
            return None
        with cls._lock:
            return cls._items.get(str(instance_id))

    @classmethod
    def get_loop(cls, instance_id: str | None) -> Any | None:
        if not instance_id:
            return None
        with cls._lock:
            return cls._loops.get(str(instance_id))

    @classmethod
    def unbind(cls, instance_id: str) -> None:
        with cls._lock:
            key = str(instance_id)
            cls._items.pop(key, None)
            cls._loops.pop(key, None)

    @classmethod
    def is_bound(cls, instance_id: str | None) -> bool:
        if not instance_id:
            return False
        with cls._lock:
            return str(instance_id) in cls._items

    @classmethod
    def list_bound_instance_ids(cls) -> list[str]:
        with cls._lock:
            return sorted(cls._items.keys())


def bind_bot_ai(instance_id: str, bot_ai: Any, loop: Any | None = None) -> None:
    BotAIRegistry.bind(instance_id=instance_id, bot_ai=bot_ai, loop=loop)


def get_bound_bot_ai(instance_id: str | None) -> Any | None:
    return BotAIRegistry.get(instance_id=instance_id)


def get_bound_bot_ai_loop(instance_id: str | None) -> Any | None:
    return BotAIRegistry.get_loop(instance_id=instance_id)


def unbind_bot_ai(instance_id: str) -> None:
    BotAIRegistry.unbind(instance_id=instance_id)
