"""Common interface for LLM providers: the coach turns the fact sheet into messages, a provider streams the answer
as text chunks."""
from abc import ABC, abstractmethod
from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from typing import Any, Literal

from ..locales import message
from ..locales.message_keys import MESSAGE_KEYS


@dataclass(frozen=True)
class Message:
    role: Literal["user", "assistant"]
    content: str


@dataclass(frozen=True)
class Chunk:
    """One stream chunk. `thinking` is the model's extended reasoning, not the answer: use it only as a progress
    signal."""
    kind: Literal["text", "thinking"]
    text: str


def message_dicts(messages: Sequence[Message], system: str | None = None) -> list[dict]:
    """Messages as provider dicts `{role, content}`, led by a `system` message when `system` is given."""
    head = [{"role": "system", "content": system}] if system is not None else []
    return head + [{"role": m.role, "content": m.content} for m in messages]


class LLMError(RuntimeError):
    """A provider call failed; carries a message key (`llm.*`) and params, and `str()` is the active locale pack's
    sentence. A first argument that is not in `MESSAGE_KEYS` is taken as an already-written sentence (`error.text`).
    """

    def __init__(self, key: str, /, **params: Any) -> None:
        if key not in MESSAGE_KEYS:
            key, params = "error.text", {"text": str(key)}
        super().__init__(key)
        self.key = key
        self.params = params

    def __str__(self) -> str:
        return message(self.key, **self.params)


class LLM(ABC):
    provider: str

    usage: dict | None = None
    """What the last finished stream reported, for benches; None when the provider reports nothing. Keys:
    `input_tokens`, `output_tokens` (thinking included), `cut` (stopped at the length cap), plus provider timings in
    seconds."""

    def __init__(self, model: str):
        self.model = model

    @abstractmethod
    def stream(self, system: str, messages: Sequence[Message], *,
               temperature: float | None = None, max_tokens: int | None = None) -> Iterator[str]:
        """Yields the answer as text chunks. Arguments the provider does not support are ignored."""

    def stream_events(self, system: str, messages: Sequence[Message],
                      **kwargs) -> Iterator["Chunk"]:
        """Like `stream()`, but each chunk says its kind. The default treats everything as `text`; providers that expose
        thinking override it. Show the thinking, don't drop it: a model can think for minutes before the first text,
        and hiding it makes the screen look dead.
        """
        for piece in self.stream(system, messages, **kwargs):
            yield Chunk("text", piece)

    def __repr__(self) -> str:
        return f"{self.provider}:{self.model}"
