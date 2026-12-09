"""Do all failures of the HTTP providers (openai_compat, ollama) arrive as `LLMError`? No network.

`httpx.stream` is swapped for a function of the same shape using a `MockTransport`.
"""
from __future__ import annotations

import contextlib
import json
import unittest
from unittest import mock

import httpx

from chess_tutor.llm import ollama, openai_compat
from chess_tutor.llm.base import LLMError, Message

QUESTION = [Message("user", "q")]


def fake_stream(handler):
    @contextlib.contextmanager
    def stream(method, url, **kwargs):
        with httpx.Client(transport=httpx.MockTransport(handler)) as client:
            with client.stream(method, url, **kwargs) as response:
                yield response
    return stream


def sse(*objs) -> bytes:
    lines = [f"data: {o if isinstance(o, str) else json.dumps(o)}\n\n" for o in objs]
    return "".join(lines).encode()


def ndjson(*objs) -> bytes:
    return "".join((o if isinstance(o, str) else json.dumps(o)) + "\n" for o in objs).encode()


class OpenAICompatTests(unittest.TestCase):
    def run_llm(self, handler) -> list[str]:
        llm = openai_compat.OpenAICompatLLM("openrouter", "m", "http://x/v1", "k")
        with mock.patch.object(openai_compat.httpx, "stream", fake_stream(handler)):
            return list(llm.stream("sys", QUESTION))

    def test_normal_stream(self):
        body = sse({"choices": [{"delta": {"content": "가"}}]},
                   {"choices": [{"delta": {"content": "나"}}]}, "[DONE]")
        self.assertEqual(self.run_llm(lambda r: httpx.Response(200, content=body)), ["가", "나"])

    def test_mid_stream_error_object(self):
        body = sse({"choices": [{"delta": {"content": "가"}}]},
                   {"error": {"message": "upstream overloaded", "code": 502}})
        with self.assertRaises(LLMError) as ctx:
            self.run_llm(lambda r: httpx.Response(200, content=body))
        self.assertIn("upstream overloaded", str(ctx.exception))

    def test_bad_json_is_llm_error(self):
        body = sse("{not json")
        with self.assertRaises(LLMError):
            self.run_llm(lambda r: httpx.Response(200, content=body))

    def test_timeout_is_llm_error(self):
        def handler(request):
            raise httpx.ReadTimeout("slow", request=request)
        with self.assertRaises(LLMError):
            self.run_llm(handler)

    def test_length_cut_is_logged(self):
        body = sse({"choices": [{"delta": {"content": "가"}, "finish_reason": "length"}]}, "[DONE]")
        with self.assertLogs("chess_tutor.llm.openai_compat", "WARNING"):
            self.assertEqual(self.run_llm(lambda r: httpx.Response(200, content=body)), ["가"])


class OllamaTests(unittest.TestCase):
    def run_llm(self, handler) -> list[str]:
        llm = ollama.OllamaLLM("m", base_url="http://x")
        with mock.patch.object(ollama.httpx, "stream", fake_stream(handler)):
            return list(llm.stream("sys", QUESTION))

    def test_normal_stream(self):
        body = ndjson({"message": {"content": "가"}}, {"message": {"content": "나"}, "done": True})
        self.assertEqual(self.run_llm(lambda r: httpx.Response(200, content=body)), ["가", "나"])

    def test_bad_json_is_llm_error(self):
        with self.assertRaises(LLMError):
            self.run_llm(lambda r: httpx.Response(200, content=ndjson("{oops")))

    def test_timeout_is_llm_error(self):
        def handler(request):
            raise httpx.ReadTimeout("slow", request=request)
        with self.assertRaises(LLMError):
            self.run_llm(handler)

    def test_length_cut_is_logged(self):
        body = ndjson({"message": {"content": "가"}, "done": True, "done_reason": "length"})
        with self.assertLogs("chess_tutor.llm.ollama", "WARNING"):
            self.assertEqual(self.run_llm(lambda r: httpx.Response(200, content=body)), ["가"])

    def test_thinking_is_a_progress_event_not_text(self):
        body = ndjson({"message": {"thinking": "hm"}}, {"message": {"content": "가"}, "done": True})
        llm = ollama.OllamaLLM("m", base_url="http://x", think=True)
        with mock.patch.object(ollama.httpx, "stream", fake_stream(lambda r: httpx.Response(200, content=body))):
            events = [(c.kind, c.text) for c in llm.stream_events("sys", QUESTION)]
        self.assertEqual(events, [("thinking", "hm"), ("text", "가")])
        self.assertEqual(self.run_llm(lambda r: httpx.Response(200, content=body)), ["가"])

    def test_final_chunk_becomes_usage(self):
        body = ndjson({"message": {"content": "가"}, "done": True, "done_reason": "stop", "prompt_eval_count": 1200,
                       "eval_count": 80, "load_duration": 2_500_000_000, "eval_duration": 4_000_000_000})
        llm = ollama.OllamaLLM("m", base_url="http://x")
        with mock.patch.object(ollama.httpx, "stream", fake_stream(lambda r: httpx.Response(200, content=body))):
            list(llm.stream("sys", QUESTION))
        self.assertEqual(llm.usage, {"input_tokens": 1200, "output_tokens": 80, "cut": False, "load_s": 2.5,
                                     "prefill_s": None, "decode_s": 4.0})


if __name__ == "__main__":
    unittest.main()
