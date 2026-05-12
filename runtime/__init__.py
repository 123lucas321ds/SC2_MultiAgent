"""Runtime orchestration placeholders."""

from .bot_ai_async_adapter import BotAIAsyncAdapter, BotAIInvokeResult
from .bot_ai_registry import bind_bot_ai, get_bound_bot_ai, unbind_bot_ai
from .game_instance import GameInstance, Phase4CycleResult, RuntimePaths
from .instance_context import InstanceContext

__all__ = [
    "BotAIAsyncAdapter",
    "BotAIInvokeResult",
    "bind_bot_ai",
    "get_bound_bot_ai",
    "unbind_bot_ai",
    "GameInstance",
    "InstanceContext",
    "Phase4CycleResult",
    "RuntimePaths",
]
