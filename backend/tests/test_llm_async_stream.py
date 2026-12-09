"""Does `async_stream` cancellation reach **the provider**? A consumer that leaves must stop the worker and close the
provider's stream, not let it run to the end of the answer."""
from __future__ import annotations

import asyncio
import threading
import time
import unittest

from chess_tutor.llm.async_stream import astream, astream_events
from chess_tutor.llm.base import LLM, Chunk, LLMError, Message

QUESTION = [Message("user", "q")]


class Endless(LLM):
    """Provider that keeps sending a chunk every 20 ms until its generator is closed."""

    provider = "fake"

    def __init__(self) -> None:
        super().__init__("endless")
        self.closed = threading.Event()
        self.closed_at: float | None = None

    def stream(self, system, messages, **kwargs):
        raise NotImplementedError

    def stream_events(self, system, messages, *, temperature=None, max_tokens=None):
        try:
            while True:
                yield Chunk("text", "첫")
                time.sleep(0.02)
        finally:
            self.closed_at = time.monotonic()
            self.closed.set()


class Plain(LLM):
    """Provider that takes only the documented keyword arguments."""

    provider = "plain"

    def __init__(self) -> None:
        super().__init__("plain")
        self.kwargs: dict = {}

    def stream(self, system, messages, *, temperature=None, max_tokens=None):
        self.kwargs = {"temperature": temperature, "max_tokens": max_tokens}
        yield "가"
        yield "나"


class Failing(LLM):
    provider = "fail"

    def __init__(self) -> None:
        super().__init__("fail")

    def stream(self, system, messages, **kwargs):
        raise ValueError("boom")
        yield ""  # noqa: unreachable — makes this a generator


class AbortTests(unittest.TestCase):
    def test_disconnect_closes_the_provider_stream(self):
        llm = Endless()

        async def scenario() -> float:
            agen = astream_events(llm, "sys", QUESTION)
            self.assertEqual((await agen.__anext__()).text, "첫")
            closed = time.monotonic()
            await agen.aclose()
            return closed

        closed = asyncio.run(scenario())
        self.assertTrue(llm.closed.wait(3), "제공자 스트림이 닫히지 않았다")
        self.assertLess(llm.closed_at - closed, 1.0)

    def test_each_call_stops_on_its_own(self):
        first, second = Endless(), Endless()

        async def scenario() -> None:
            a = astream_events(first, "sys", QUESTION)
            b = astream_events(second, "sys", QUESTION)
            await a.__anext__()
            await b.__anext__()
            await a.aclose()
            self.assertTrue(await asyncio.to_thread(first.closed.wait, 3))
            self.assertFalse(second.closed.is_set(), "다른 호출까지 멈췄다")
            await b.aclose()

        asyncio.run(scenario())
        self.assertTrue(second.closed.wait(3))

    def test_text_only_providers_stream(self):
        llm = Plain()

        async def scenario() -> list[str]:
            return [piece async for piece in astream(llm, "sys", QUESTION, temperature=0.3)]

        self.assertEqual(asyncio.run(scenario()), ["가", "나"])
        self.assertEqual(llm.kwargs, {"temperature": 0.3, "max_tokens": None})

    def test_provider_errors_become_llm_errors(self):
        async def scenario() -> None:
            async for _ in astream(Failing(), "sys", QUESTION):
                pass

        with self.assertRaises(LLMError):
            asyncio.run(scenario())


if __name__ == "__main__":
    unittest.main()
