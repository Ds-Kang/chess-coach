"""OpenAI-compatible /chat/completions endpoints: free-tier clouds (Groq, OpenRouter `:free` models, Gemini) and local
servers (LM Studio, llama.cpp), selected by preset. Free tiers have request limits and may use inputs for training.
"""
import json
import logging
from collections.abc import Iterator, Sequence

import httpx

from .base import LLM, LLMError, Message, message_dicts

log = logging.getLogger(__name__)

# Preset name: (base_url, API key environment variable). No default model: provider model names change often.
PRESETS: dict[str, tuple[str | None, str | None]] = {
    "groq": ("https://api.groq.com/openai/v1", "GROQ_API_KEY"),
    "openrouter": ("https://openrouter.ai/api/v1", "OPENROUTER_API_KEY"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/openai", "GEMINI_API_KEY"),
    "openai": ("https://api.openai.com/v1", "OPENAI_API_KEY"),
    "lmstudio": ("http://localhost:1234/v1", None),
    "llamacpp": ("http://localhost:8080/v1", None),
    "openai_compat": (None, "OPENAI_COMPAT_API_KEY"),  # base_url comes from OPENAI_COMPAT_BASE_URL
}


class OpenAICompatLLM(LLM):
    def __init__(self, provider: str, model: str, base_url: str, api_key: str | None = None):
        super().__init__(model)
        self.provider = provider
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key

    def stream(self, system: str, messages: Sequence[Message], *,
               temperature: float | None = None, max_tokens: int | None = None) -> Iterator[str]:
        payload = {
            "model": self.model,
            "messages": message_dicts(messages, system),
            "stream": True,
        }
        if self.provider == "openai":
            # OpenAI: `max_tokens` is deprecated for `max_completion_tokens`, and reasoning models (o*, gpt-5*)
            # accept only the default temperature.
            if max_tokens is not None:
                payload["max_completion_tokens"] = max_tokens
            if temperature is not None and not self.model.startswith(("o1", "o3", "o4", "gpt-5")):
                payload["temperature"] = temperature
        else:
            if temperature is not None:
                payload["temperature"] = temperature
            if max_tokens is not None:
                payload["max_tokens"] = max_tokens
        headers = {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}
        try:
            with httpx.stream("POST", f"{self.base_url}/chat/completions", json=payload, headers=headers,
                              timeout=httpx.Timeout(300.0, connect=10.0)) as r:
                if r.status_code >= 400:
                    r.read()
                    raise LLMError("llm.compat.status", provider=self.provider, status=r.status_code, detail=r.text[:300])
                for line in r.iter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if data == "[DONE]":
                        break
                    try:
                        chunk = json.loads(data)
                    except json.JSONDecodeError as e:
                        raise LLMError("llm.compat.unreadable", provider=self.provider, detail=data[:200]) from e
                    if not isinstance(chunk, dict):
                        continue
                    # Mid-stream errors arrive as `{"error": ...}` inside a 200 response (OpenRouter etc.); dropping
                    # them would silently cut the answer short.
                    if error := chunk.get("error"):
                        message = error.get("message") if isinstance(error, dict) else error
                        raise LLMError("llm.compat.error", provider=self.provider, detail=str(message)[:300])
                    for choice in chunk.get("choices", []):
                        if text := (choice.get("delta") or {}).get("content"):
                            yield text
                        if choice.get("finish_reason") == "length":
                            log.warning("%s:%s answer was cut at the length cap (finish_reason=length)",
                                        self.provider, self.model)
        except httpx.ConnectError as e:
            raise LLMError("llm.compat.connect", provider=self.provider, url=self.base_url) from e
        except httpx.TimeoutException as e:
            raise LLMError("llm.compat.timeout", provider=self.provider, error=type(e).__name__) from e
        except httpx.HTTPError as e:
            raise LLMError("llm.compat.transport", provider=self.provider, error=type(e).__name__) from e
