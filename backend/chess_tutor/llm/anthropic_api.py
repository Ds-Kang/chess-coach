"""Claude API (billed per token), streamed with the official anthropic SDK (2.x, API version 2026-10-21).

Auth: the key from the Settings page or ANTHROPIC_API_KEY, or an `ant auth login` profile (the SDK finds it without a
key). Sampling arguments such as `temperature` are never sent: the API rejects them on every model.
"""
import logging
from collections.abc import Iterator, Sequence

from .base import LLM, Chunk, LLMError, Message, message_dicts

log = logging.getLogger(__name__)

# What `think=False` sends, by model id prefix (first match wins). Claude 5 models think by default, and thinking
# counts against `max_tokens`, so a short answer cap can end before any text. Where thinking cannot be turned off,
# the lowest effort is the closest setting. Models not listed (Claude 4.x) do not think unless asked.
THINK_OFF = (
    ("claude-sonnet-5-5", {"thinking": {"type": "between_tools"}}),
    ("claude-opus-5-5", {"output_config": {"effort": "low"}}),
    ("claude-fable", {"output_config": {"effort": "low"}}),
    ("claude-mythos", {"output_config": {"effort": "low"}}),
    ("claude-haiku-5-5", {"thinking": {"type": "disabled"}}),
    ("claude-opus-5", {"thinking": {"type": "disabled"}}),
    ("claude-sonnet-5", {"thinking": {"type": "disabled"}}),
)
# Models with adaptive thinking; older ones take only a fixed thinking budget, which does not fit the chat's answer
# cap, so `think=True` leaves them without thinking.
ADAPTIVE_PREFIXES = ("claude-fable", "claude-mythos", "claude-opus-5", "claude-sonnet-5", "claude-haiku-5",
                     "claude-opus-4-8", "claude-opus-4-7", "claude-opus-4-6", "claude-sonnet-4-6")


def thinking_params(model: str, think: bool | None) -> dict:
    """Request fields for `think`: None sends nothing (the model's default), True asks for adaptive thinking with a
    readable summary, False turns thinking off where the model allows it."""
    if think is None:
        return {}
    if think:
        if model.startswith(ADAPTIVE_PREFIXES):
            return {"thinking": {"type": "adaptive", "display": "summarized"}}
        return {}
    return next((params for prefix, params in THINK_OFF if model.startswith(prefix)), {})


def _usage(final) -> dict:
    usage = getattr(final, "usage", None)
    details = getattr(usage, "output_tokens_details", None)
    return {"input_tokens": getattr(usage, "input_tokens", None),
            "output_tokens": getattr(usage, "output_tokens", None),
            "thinking_tokens": getattr(details, "thinking_tokens", None),
            "cache_read_input_tokens": getattr(usage, "cache_read_input_tokens", None),
            "cut": final.stop_reason == "max_tokens"}


class AnthropicLLM(LLM):
    provider = "anthropic"

    def __init__(self, model: str = "claude-haiku-4-5", api_key: str | None = None, think: bool | None = False):
        super().__init__(model)
        try:
            import anthropic
        except ImportError as e:
            raise LLMError("llm.anthropic.missing_package") from e
        self._anthropic = anthropic
        self.think = think
        try:
            self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        except anthropic.AnthropicError as e:  # a broken `ant` profile
            raise LLMError("llm.anthropic.error", error=type(e).__name__) from e
        # Without any credential the SDK fails only at request time, with a TypeError.
        if not (self.client.api_key or self.client.auth_token or self.client.credentials):
            raise LLMError("llm.needs_key", provider=self.provider, var="ANTHROPIC_API_KEY")

    def stream(self, system: str, messages: Sequence[Message], *,
               temperature: float | None = None, max_tokens: int | None = None) -> Iterator[str]:
        for chunk in self.stream_events(system, messages, max_tokens=max_tokens):
            if chunk.kind == "text":
                yield chunk.text

    def stream_events(self, system: str, messages: Sequence[Message], *,
                      temperature: float | None = None, max_tokens: int | None = None) -> Iterator[Chunk]:
        """Thinking arrives as `thinking` chunks only when the request asks for a summary; it counts against
        `max_tokens` like the answer."""
        anthropic = self._anthropic
        kwargs = {
            "model": self.model,
            "max_tokens": max_tokens or 16000,
            "system": system,
            "messages": message_dicts(messages),
            **thinking_params(self.model, self.think),
        }
        self.usage = None
        try:
            with self.client.messages.stream(**kwargs) as stream:
                for event in stream:
                    if event.type == "thinking" and event.thinking:
                        yield Chunk("thinking", event.thinking)
                    elif event.type == "text" and event.text:
                        yield Chunk("text", event.text)
                final = stream.get_final_message()
        except anthropic.AuthenticationError as e:
            raise LLMError("llm.anthropic.auth") from e
        except anthropic.NotFoundError as e:
            raise LLMError("llm.anthropic.model_not_found", model=self.model) from e
        except anthropic.RateLimitError as e:
            raise LLMError("llm.anthropic.rate_limited") from e
        except anthropic.APIStatusError as e:
            raise LLMError("llm.anthropic.status", status=e.status_code, detail=e.message) from e
        except anthropic.APIConnectionError as e:
            raise LLMError("llm.anthropic.connect") from e
        except anthropic.AnthropicError as e:
            raise LLMError("llm.anthropic.error", error=type(e).__name__) from e
        self.usage = _usage(final)
        if self.usage["cut"]:
            log.warning("anthropic:%s answer was cut at the length cap (stop_reason=max_tokens)", self.model)
        if final.stop_reason == "refusal":
            raise LLMError("llm.anthropic.refusal")
