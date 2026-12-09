"""The `anthropic` provider against a fake `anthropic` module (CI has no SDK): request fields, thinking per model,
usage and length cut, error mapping. No network."""
from __future__ import annotations

import os
import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from chess_tutor import app_settings
from chess_tutor.llm import anthropic_api, factory
from chess_tutor.llm.anthropic_api import AnthropicLLM, thinking_params
from chess_tutor.llm.base import LLMError, Message

QUESTION = [Message("user", "q")]
STREAM_ARGS = {"max_tokens", "messages", "model", "system", "thinking", "output_config"}


def fake_sdk(events=(), *, final=None):
    """A module shaped like `anthropic` 2.x: `messages.stream()` takes only known keyword arguments (as the SDK, which
    has no `temperature`), records them, then yields `events`, or raises `sdk.error` when one is set."""
    sdk = types.ModuleType("anthropic")

    class AnthropicError(Exception):
        pass

    class APIStatusError(AnthropicError):
        def __init__(self, message="boom", status_code=500):
            super().__init__(message)
            self.message, self.status_code = message, status_code

    sdk.AnthropicError, sdk.APIStatusError = AnthropicError, APIStatusError
    for name in ("AuthenticationError", "NotFoundError", "RateLimitError"):
        setattr(sdk, name, type(name, (APIStatusError,), {}))
    sdk.APIConnectionError = type("APIConnectionError", (AnthropicError,), {})
    sdk.CredentialsError = type("CredentialsError", (AnthropicError,), {})
    sdk.calls, sdk.error = [], None
    done = final or SimpleNamespace(stop_reason="end_turn", usage=SimpleNamespace(
        input_tokens=900, output_tokens=40, cache_read_input_tokens=0,
        output_tokens_details=SimpleNamespace(thinking_tokens=0)))

    class Stream:
        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def __iter__(self):
            if sdk.error is not None:
                raise sdk.error
            yield from events

        def get_final_message(self):
            return done

    class Messages:
        def stream(self, **kwargs):
            unknown = set(kwargs) - STREAM_ARGS
            if unknown:
                raise TypeError(f"stream() got an unexpected keyword argument {sorted(unknown)[0]!r}")
            sdk.calls.append(kwargs)
            return Stream()

    class Anthropic:
        def __init__(self, api_key=None):
            self.api_key, self.auth_token, self.credentials = api_key, None, None
            self.messages = Messages()

    sdk.Anthropic = Anthropic
    return sdk


def text(t):
    return SimpleNamespace(type="text", text=t)


def thinking(t):
    return SimpleNamespace(type="thinking", thinking=t)


class AnthropicProviderTests(unittest.TestCase):
    def make(self, sdk, model="claude-haiku-5-5", **kwargs) -> AnthropicLLM:
        patcher = mock.patch.dict(sys.modules, {"anthropic": sdk})
        patcher.start()
        self.addCleanup(patcher.stop)
        return AnthropicLLM(model, api_key="sk-test", **kwargs)

    def test_temperature_is_never_sent(self):
        sdk = fake_sdk([text("Hi")])
        llm = self.make(sdk, "claude-haiku-4-5")
        self.assertEqual(list(llm.stream("sys", QUESTION, temperature=0.3, max_tokens=700)), ["Hi"])
        self.assertNotIn("temperature", sdk.calls[0])
        self.assertEqual(sdk.calls[0]["max_tokens"], 700)

    def test_thinking_is_turned_off_by_default_per_model(self):
        sdk = fake_sdk([text("a")])
        list(self.make(sdk, "claude-haiku-5-5").stream("sys", QUESTION))
        self.assertEqual(sdk.calls[0]["thinking"], {"type": "disabled"})
        self.assertEqual(thinking_params("claude-sonnet-5-5", False), {"thinking": {"type": "between_tools"}})
        self.assertEqual(thinking_params("claude-sonnet-5", False), {"thinking": {"type": "disabled"}})
        self.assertEqual(thinking_params("claude-opus-5", False), {"thinking": {"type": "disabled"}})
        self.assertEqual(thinking_params("claude-opus-5-5", False), {"output_config": {"effort": "low"}})
        self.assertEqual(thinking_params("claude-haiku-4-5", False), {})

    def test_thinking_on_asks_for_a_summary_where_adaptive_exists(self):
        on = {"thinking": {"type": "adaptive", "display": "summarized"}}
        self.assertEqual(thinking_params("claude-haiku-5-5", True), on)
        self.assertEqual(thinking_params("claude-sonnet-4-6", True), on)
        self.assertEqual(thinking_params("claude-haiku-4-5", True), {})
        self.assertEqual(thinking_params("claude-haiku-5-5", None), {})

    def test_thinking_deltas_are_progress_chunks_not_text(self):
        sdk = fake_sdk([thinking("plan"), thinking(""), text("Answer")])
        chunks = list(self.make(sdk, think=True).stream_events("sys", QUESTION))
        self.assertEqual([(c.kind, c.text) for c in chunks], [("thinking", "plan"), ("text", "Answer")])
        self.assertEqual(sdk.calls[0]["thinking"]["type"], "adaptive")

    def test_usage_is_filled_and_max_tokens_is_a_cut(self):
        final = SimpleNamespace(stop_reason="max_tokens", usage=SimpleNamespace(
            input_tokens=1200, output_tokens=700, cache_read_input_tokens=None,
            output_tokens_details=SimpleNamespace(thinking_tokens=650)))
        llm = self.make(fake_sdk([text("x")], final=final))
        with self.assertLogs("chess_tutor.llm.anthropic_api", "WARNING") as logs:
            list(llm.stream("sys", QUESTION, max_tokens=700))
        self.assertIn("length cap", logs.output[0])
        self.assertEqual(llm.usage, {"input_tokens": 1200, "output_tokens": 700, "thinking_tokens": 650,
                                     "cache_read_input_tokens": None, "cut": True})
        llm = self.make(fake_sdk([text("x")]))
        list(llm.stream("sys", QUESTION))
        self.assertFalse(llm.usage["cut"])

    def test_refusal_is_an_llm_error(self):
        final = SimpleNamespace(stop_reason="refusal", usage=SimpleNamespace(input_tokens=1, output_tokens=0))
        with self.assertRaises(LLMError) as ctx:
            list(self.make(fake_sdk([], final=final)).stream("sys", QUESTION))
        self.assertEqual(ctx.exception.key, "llm.anthropic.refusal")

    def test_errors_map_to_llm_error_keys(self):
        cases = [(lambda s: s.AuthenticationError("bad", 401), "llm.anthropic.auth"),
                 (lambda s: s.NotFoundError("nope", 404), "llm.anthropic.model_not_found"),
                 (lambda s: s.RateLimitError("slow", 429), "llm.anthropic.rate_limited"),
                 (lambda s: s.APIStatusError("overloaded", 529), "llm.anthropic.status"),
                 (lambda s: s.APIConnectionError(), "llm.anthropic.connect"),
                 (lambda s: s.CredentialsError("no profile"), "llm.anthropic.error")]
        for build, key in cases:
            with self.subTest(key=key):
                sdk = fake_sdk()
                sdk.error = build(sdk)
                with self.assertRaises(LLMError) as ctx:
                    list(self.make(sdk).stream("sys", QUESTION))
                self.assertEqual(ctx.exception.key, key)
        self.assertEqual(ctx.exception.params, {"error": "CredentialsError"})

    def test_no_credentials_fails_at_construction(self):
        with mock.patch.dict(sys.modules, {"anthropic": fake_sdk()}), self.assertRaises(LLMError) as ctx:
            AnthropicLLM("claude-haiku-5-5")
        self.assertEqual(ctx.exception.key, "llm.needs_key")

    def test_broken_profile_fails_at_construction(self):
        sdk = fake_sdk()

        def broken(**kwargs):
            raise sdk.CredentialsError("Config file not found")

        sdk.Anthropic = broken
        with mock.patch.dict(sys.modules, {"anthropic": sdk}), self.assertRaises(LLMError) as ctx:
            AnthropicLLM("claude-haiku-5-5")
        self.assertEqual((ctx.exception.key, ctx.exception.params),
                         ("llm.anthropic.error", {"error": "CredentialsError"}))

    def test_missing_package_is_an_llm_error(self):
        with mock.patch.dict(sys.modules, {"anthropic": None}), self.assertRaises(LLMError) as ctx:
            AnthropicLLM("claude-haiku-5-5", api_key="sk-test")
        self.assertEqual(ctx.exception.key, "llm.anthropic.missing_package")


class FactoryTests(unittest.TestCase):
    def setUp(self):
        env_choice = {"provider": "ollama", "model": None, "source": "env", "removed": None}
        for patcher in (mock.patch.dict(sys.modules, {"anthropic": fake_sdk()}),
                        mock.patch.dict(os.environ, {"ANTHROPIC_API_KEY": ""}),
                        mock.patch("chess_tutor.llm.factory.load_env"),
                        mock.patch.object(app_settings, "llm_effective", return_value=env_choice),
                        mock.patch.object(app_settings, "api_key", return_value="sk-stored")):
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_thinks_only_when_asked(self):
        os.environ.pop("ANTHROPIC_THINK", None)
        self.assertIs(factory.get_llm("anthropic", "claude-haiku-5-5").think, False)
        os.environ["ANTHROPIC_THINK"] = "true"
        self.assertIs(factory.get_llm("anthropic", "claude-haiku-5-5").think, True)

    def test_given_key_wins_over_the_stored_one(self):
        self.assertEqual(factory.get_llm("anthropic", "claude-haiku-5-5").client.api_key, "sk-stored")
        llm = factory.get_llm("anthropic", "claude-haiku-5-5", api_key="sk-given")
        self.assertEqual(llm.client.api_key, "sk-given")
        self.assertEqual(repr(llm), "anthropic:claude-haiku-5-5")


class TableTests(unittest.TestCase):
    def test_every_off_entry_is_reachable(self):
        """First match wins, so no entry may extend an earlier, shorter prefix."""
        prefixes = [p for p, _ in anthropic_api.THINK_OFF]
        for i, prefix in enumerate(prefixes):
            for later in prefixes[i + 1:]:
                self.assertFalse(later.startswith(prefix), (prefix, later))


if __name__ == "__main__":
    unittest.main()
