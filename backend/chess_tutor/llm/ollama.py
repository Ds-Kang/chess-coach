"""Ollama local models, streamed from the native /api/chat as NDJSON.

The native API is used instead of the OpenAI-compatible endpoint because it accepts `think` (turning thinking mode
off) and `num_ctx`.
"""
import json
import logging
from collections.abc import Iterator, Sequence

import httpx

from .base import LLM, Chunk, LLMError, Message, message_dicts

log = logging.getLogger(__name__)


def _seconds(ns) -> float | None:
    return round(ns / 1e9, 3) if isinstance(ns, (int, float)) else None


def _usage(done: dict) -> dict:
    """`LLM.usage` from the final NDJSON chunk (durations there are nanoseconds)."""
    return {"input_tokens": done.get("prompt_eval_count"), "output_tokens": done.get("eval_count"),
            "cut": done.get("done_reason") == "length", "load_s": _seconds(done.get("load_duration")),
            "prefill_s": _seconds(done.get("prompt_eval_duration")), "decode_s": _seconds(done.get("eval_duration"))}


class OllamaLLM(LLM):
    provider = "ollama"

    def __init__(self, model: str, base_url: str = "http://localhost:11434",
                 num_ctx: int | None = 8192, think: bool | None = None):
        super().__init__(model)
        self.base_url = base_url.rstrip("/")
        self.num_ctx = num_ctx
        self.think = think  # None: not sent (some models have no thinking mode)

    def stream(self, system: str, messages: Sequence[Message], *,
               temperature: float | None = None, max_tokens: int | None = None) -> Iterator[str]:
        for chunk in self.stream_events(system, messages, temperature=temperature, max_tokens=max_tokens):
            if chunk.kind == "text":
                yield chunk.text

    def stream_events(self, system: str, messages: Sequence[Message], *,
                      temperature: float | None = None, max_tokens: int | None = None) -> Iterator[Chunk]:
        """Thinking arrives in `message.thinking`; its tokens count against `num_predict` like the answer's."""
        options = {k: v for k, v in {"temperature": temperature, "num_ctx": self.num_ctx,
                                     "num_predict": max_tokens}.items() if v is not None}
        payload = {
            "model": self.model,
            "messages": message_dicts(messages, system),
            "stream": True,
            "options": options,
        }
        if self.think is not None:
            payload["think"] = self.think
        self.usage = None
        try:
            with httpx.stream("POST", f"{self.base_url}/api/chat", json=payload,
                              timeout=httpx.Timeout(300.0, connect=5.0)) as r:
                if r.status_code >= 400:
                    r.read()
                    raise LLMError("llm.ollama.status", status=r.status_code, detail=r.text[:300],
                                   model=self.model)
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        chunk = json.loads(line)
                    except json.JSONDecodeError as e:
                        raise LLMError("llm.ollama.unreadable", detail=line[:200]) from e
                    if chunk.get("error"):
                        raise LLMError("llm.ollama.error", detail=chunk["error"])
                    message = chunk.get("message") or {}
                    if thinking := message.get("thinking"):
                        yield Chunk("thinking", thinking)
                    if text := message.get("content"):
                        yield Chunk("text", text)
                    if chunk.get("done"):
                        self.usage = _usage(chunk)
                        if self.usage["cut"]:
                            log.warning("ollama:%s answer was cut at the length cap (done_reason=length)", self.model)
                        break
        except httpx.ConnectError as e:
            raise LLMError("llm.ollama.connect", url=self.base_url) from e
        except httpx.TimeoutException as e:
            raise LLMError("llm.ollama.timeout", error=type(e).__name__) from e
        except httpx.HTTPError as e:
            raise LLMError("llm.ollama.transport", error=type(e).__name__) from e
