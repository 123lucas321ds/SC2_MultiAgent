from __future__ import annotations

import asyncio
import threading
import unittest

from runtime.bot_ai_async_adapter import BotAIAsyncAdapter


class _FakeAsyncBot:
    def sync_value(self, value):  # noqa: ANN001,ANN201
        return value

    async def async_value(self, value):  # noqa: ANN001,ANN201
        await asyncio.sleep(0.01)
        return value

    async def async_slow(self):  # noqa: ANN201
        await asyncio.sleep(0.2)
        return "slow"


def _start_event_loop_thread():
    loop = asyncio.new_event_loop()
    ready = threading.Event()

    def _run() -> None:
        asyncio.set_event_loop(loop)
        ready.set()
        loop.run_forever()

    thread = threading.Thread(target=_run, daemon=True)
    thread.start()
    ready.wait(timeout=2.0)
    return loop, thread


def _stop_event_loop_thread(loop: asyncio.AbstractEventLoop, thread: threading.Thread) -> None:
    loop.call_soon_threadsafe(loop.stop)
    thread.join(timeout=2.0)
    loop.close()


class TestBotAIAsyncAdapter(unittest.TestCase):
    def test_invoke_sync_cross_loop_success(self) -> None:
        bot = _FakeAsyncBot()
        loop, thread = _start_event_loop_thread()
        adapter = BotAIAsyncAdapter(
            bot_lookup=lambda _: bot,
            loop_lookup=lambda _: loop,
            default_timeout_sec=1.0,
        )
        try:
            result = adapter.invoke_sync(
                instance_id="instance_a",
                bot_ai=bot,
                method_name="async_value",
                args=(123,),
            )
        finally:
            _stop_event_loop_thread(loop, thread)
        self.assertTrue(result.ok)
        self.assertEqual(result.value, 123)

    def test_invoke_sync_timeout(self) -> None:
        bot = _FakeAsyncBot()
        loop, thread = _start_event_loop_thread()
        adapter = BotAIAsyncAdapter(
            bot_lookup=lambda _: bot,
            loop_lookup=lambda _: loop,
            default_timeout_sec=0.05,
        )
        try:
            result = adapter.invoke_sync(
                instance_id="instance_a",
                bot_ai=bot,
                method_name="async_slow",
            )
        finally:
            _stop_event_loop_thread(loop, thread)
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "bot_ai_awaitable_timeout")


class TestBotAIAsyncAdapterAsync(unittest.IsolatedAsyncioTestCase):
    async def test_invoke_sync_conflict_inside_owner_loop(self) -> None:
        bot = _FakeAsyncBot()
        current_loop = asyncio.get_running_loop()
        adapter = BotAIAsyncAdapter(
            bot_lookup=lambda _: bot,
            loop_lookup=lambda _: current_loop,
            default_timeout_sec=1.0,
        )
        result = adapter.invoke_sync(
            instance_id="instance_same_loop",
            bot_ai=bot,
            method_name="async_value",
            args=(1,),
        )
        self.assertFalse(result.ok)
        self.assertEqual(result.error_code, "bot_ai_awaitable_owner_loop_conflict")

    async def test_invoke_async_same_loop_success(self) -> None:
        bot = _FakeAsyncBot()
        current_loop = asyncio.get_running_loop()
        adapter = BotAIAsyncAdapter(
            bot_lookup=lambda _: bot,
            loop_lookup=lambda _: current_loop,
            default_timeout_sec=1.0,
        )
        result = await adapter.invoke_async(
            instance_id="instance_same_loop",
            bot_ai=bot,
            method_name="async_value",
            args=(88,),
        )
        self.assertTrue(result.ok)
        self.assertEqual(result.value, 88)


if __name__ == "__main__":
    unittest.main()

