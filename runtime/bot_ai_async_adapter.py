from __future__ import annotations

import asyncio
import concurrent.futures
import inspect
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from .bot_ai_registry import get_bound_bot_ai, get_bound_bot_ai_loop


@dataclass(frozen=True)
class BotAIInvokeResult:
    ok: bool
    value: Any | None = None
    error_code: str | None = None
    detail: str | None = None


class BotAIAsyncAdapter:
    """
    Unified adapter for BotAI method invocation with awaitable resolution.

    It centralizes:
    - owner-loop lookup per game instance
    - same-loop await vs cross-loop thread-safe scheduling
    - timeout and cancellation handling
    - normalized error codes
    """

    def __init__(
        self,
        bot_lookup: Callable[[str | None], Any | None] | None = None,
        loop_lookup: Callable[[str | None], Any | None] | None = None,
        default_timeout_sec: float = 10.0,
    ) -> None:
        self._bot_lookup = bot_lookup or get_bound_bot_ai
        self._loop_lookup = loop_lookup or get_bound_bot_ai_loop
        self._default_timeout_sec = float(default_timeout_sec)

    def get_bot_ai(self, instance_id: str | None) -> Any | None:
        return self._bot_lookup(instance_id)

    def get_owner_loop(self, instance_id: str | None, bot_ai: Any) -> Any | None:
        owner_loop = self._loop_lookup(instance_id)
        if owner_loop is not None:
            return owner_loop
        return getattr(bot_ai, "_sc2_02_event_loop", None)

    def invoke_sync(
        self,
        *,
        instance_id: str | None,
        bot_ai: Any,
        method_name: str,
        timeout_sec: float | None = None,
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
    ) -> BotAIInvokeResult:
        target = getattr(bot_ai, method_name, None)
        if target is None:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_method_missing",
                detail=f"method={method_name}",
            )
        call_kwargs = kwargs or {}
        try:
            value = target(*args, **call_kwargs) if callable(target) else target
        except Exception as exc:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_call_failed",
                detail=f"{type(exc).__name__}: {exc}",
            )
        if inspect.isawaitable(value):
            return self._resolve_awaitable_sync(
                instance_id=instance_id,
                bot_ai=bot_ai,
                awaitable=value,
                timeout_sec=timeout_sec,
            )
        return BotAIInvokeResult(ok=True, value=value)

    async def invoke_async(
        self,
        *,
        instance_id: str | None,
        bot_ai: Any,
        method_name: str,
        timeout_sec: float | None = None,
        args: tuple[Any, ...] = (),
        kwargs: dict[str, Any] | None = None,
    ) -> BotAIInvokeResult:
        target = getattr(bot_ai, method_name, None)
        if target is None:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_method_missing",
                detail=f"method={method_name}",
            )
        call_kwargs = kwargs or {}
        try:
            value = target(*args, **call_kwargs) if callable(target) else target
        except Exception as exc:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_call_failed",
                detail=f"{type(exc).__name__}: {exc}",
            )
        if inspect.isawaitable(value):
            return await self._resolve_awaitable_async(
                instance_id=instance_id,
                bot_ai=bot_ai,
                awaitable=value,
                timeout_sec=timeout_sec,
            )
        return BotAIInvokeResult(ok=True, value=value)

    def _resolve_awaitable_sync(
        self,
        *,
        instance_id: str | None,
        bot_ai: Any,
        awaitable: Awaitable[Any],
        timeout_sec: float | None,
    ) -> BotAIInvokeResult:
        timeout = self._effective_timeout(timeout_sec)
        running_loop = _try_get_running_loop()
        owner_loop = self.get_owner_loop(instance_id, bot_ai)
        if owner_loop is not None and getattr(owner_loop, "is_running", lambda: False)():
            if running_loop is owner_loop:
                _close_awaitable_if_needed(awaitable)
                return BotAIInvokeResult(
                    ok=False,
                    error_code="bot_ai_awaitable_owner_loop_conflict",
                    detail="cannot sync-wait awaitable inside owner event loop",
                )
            future = asyncio.run_coroutine_threadsafe(_to_coroutine(awaitable), owner_loop)
            try:
                return BotAIInvokeResult(ok=True, value=future.result(timeout=timeout))
            except concurrent.futures.TimeoutError:
                future.cancel()
                return BotAIInvokeResult(
                    ok=False,
                    error_code="bot_ai_awaitable_timeout",
                    detail=f"timeout={timeout:.2f}s",
                )
            except Exception as exc:
                return BotAIInvokeResult(
                    ok=False,
                    error_code="bot_ai_call_failed",
                    detail=f"{type(exc).__name__}: {exc}",
                )

        if running_loop is not None:
            _close_awaitable_if_needed(awaitable)
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_awaitable_running_loop_conflict",
                detail="cannot sync-wait awaitable inside an active event loop",
            )
        try:
            value = asyncio.run(asyncio.wait_for(_to_coroutine(awaitable), timeout=timeout))
            return BotAIInvokeResult(ok=True, value=value)
        except asyncio.TimeoutError:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_awaitable_timeout",
                detail=f"timeout={timeout:.2f}s",
            )
        except Exception as exc:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_call_failed",
                detail=f"{type(exc).__name__}: {exc}",
            )

    async def _resolve_awaitable_async(
        self,
        *,
        instance_id: str | None,
        bot_ai: Any,
        awaitable: Awaitable[Any],
        timeout_sec: float | None,
    ) -> BotAIInvokeResult:
        timeout = self._effective_timeout(timeout_sec)
        running_loop = asyncio.get_running_loop()
        owner_loop = self.get_owner_loop(instance_id, bot_ai)
        if owner_loop is not None and getattr(owner_loop, "is_running", lambda: False)():
            if running_loop is owner_loop:
                try:
                    value = await asyncio.wait_for(_to_coroutine(awaitable), timeout=timeout)
                    return BotAIInvokeResult(ok=True, value=value)
                except asyncio.TimeoutError:
                    return BotAIInvokeResult(
                        ok=False,
                        error_code="bot_ai_awaitable_timeout",
                        detail=f"timeout={timeout:.2f}s",
                    )
                except Exception as exc:
                    return BotAIInvokeResult(
                        ok=False,
                        error_code="bot_ai_call_failed",
                        detail=f"{type(exc).__name__}: {exc}",
                    )

            future = asyncio.run_coroutine_threadsafe(_to_coroutine(awaitable), owner_loop)
            wrapped = asyncio.wrap_future(future)
            try:
                value = await asyncio.wait_for(wrapped, timeout=timeout)
                return BotAIInvokeResult(ok=True, value=value)
            except asyncio.TimeoutError:
                future.cancel()
                return BotAIInvokeResult(
                    ok=False,
                    error_code="bot_ai_awaitable_timeout",
                    detail=f"timeout={timeout:.2f}s",
                )
            except Exception as exc:
                return BotAIInvokeResult(
                    ok=False,
                    error_code="bot_ai_call_failed",
                    detail=f"{type(exc).__name__}: {exc}",
                )

        try:
            value = await asyncio.wait_for(_to_coroutine(awaitable), timeout=timeout)
            return BotAIInvokeResult(ok=True, value=value)
        except asyncio.TimeoutError:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_awaitable_timeout",
                detail=f"timeout={timeout:.2f}s",
            )
        except Exception as exc:
            return BotAIInvokeResult(
                ok=False,
                error_code="bot_ai_call_failed",
                detail=f"{type(exc).__name__}: {exc}",
            )

    def _effective_timeout(self, timeout_sec: float | None) -> float:
        if timeout_sec is None:
            return self._default_timeout_sec
        normalized = float(timeout_sec)
        if normalized <= 0:
            return self._default_timeout_sec
        return normalized


def _try_get_running_loop() -> asyncio.AbstractEventLoop | None:
    try:
        return asyncio.get_running_loop()
    except RuntimeError:
        return None


def _to_coroutine(awaitable: Awaitable[Any]) -> Awaitable[Any]:
    if inspect.iscoroutine(awaitable):
        return awaitable

    async def _await_passthrough() -> Any:
        return await awaitable

    return _await_passthrough()


def _close_awaitable_if_needed(awaitable: Awaitable[Any]) -> None:
    close = getattr(awaitable, "close", None)
    if callable(close):
        try:
            close()
        except Exception:
            pass
