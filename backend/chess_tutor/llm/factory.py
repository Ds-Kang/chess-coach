"""Picks the LLM provider: the Settings page first (`app_settings`), else environment variables (.env). Code only
calls `get_llm()`.

LLM_PROVIDER  ollama (default) | anthropic | groq | openrouter | gemini | openai | lmstudio | llamacpp
              | openai_compat
LLM_MODEL     omitted means the provider default. Free cloud presets change model names often, so always set it.
A key typed on the Settings page wins over the same variable in `.env`.
"""
from .. import app_settings
from ..config import env, load_env
from .base import LLM, LLMError

DEFAULT_MODELS = {
    "ollama": "gemma4:e4b-it-qat",
    "anthropic": "claude-haiku-4-5",
    "lmstudio": "local-model",  # LM Studio uses the loaded model, so the name hardly matters
    "llamacpp": "local-model",
}


def _bool(value: str | None) -> bool | None:
    return None if value is None else value.strip().lower() in ("1", "true", "yes", "on")


def get_llm(provider: str | None = None, model: str | None = None, api_key: str | None = None) -> LLM:
    """`api_key` wins over the stored and `.env` keys (benches read the stored key before switching to a temporary
    data folder)."""
    load_env()
    choice = app_settings.llm_effective()
    provider = (provider or choice["provider"] or "").lower()
    if not provider or provider in app_settings.REMOVED_PROVIDERS:
        raise LLMError("llm.provider_removed")
    env_model = choice["model"] if provider == choice["provider"] else None  # other provider: no .env model
    model = model or env_model or DEFAULT_MODELS.get(provider)

    if provider == "ollama":
        from .ollama import OllamaLLM
        # Thinking is off unless asked for: models that think by default (gemma4) spend the whole answer cap on it and
        # return no text. Models without a thinking mode accept `think: false`.
        return OllamaLLM(model, base_url=env("OLLAMA_BASE_URL", "http://localhost:11434"),
                         num_ctx=int(env("OLLAMA_NUM_CTX", "8192")), think=_bool(env("OLLAMA_THINK", "false")))
    if provider == "anthropic":
        from .anthropic_api import AnthropicLLM
        # Off unless asked for, as with Ollama: Claude 5 models think by default and can spend the answer cap on it.
        return AnthropicLLM(model, api_key=api_key or app_settings.api_key("anthropic"),
                            think=_bool(env("ANTHROPIC_THINK", "false")))

    from .openai_compat import PRESETS, OpenAICompatLLM
    if provider not in PRESETS:
        raise LLMError("llm.unknown_provider", provider=provider)
    base_url, key_var = PRESETS[provider]
    base_url = base_url or env("OPENAI_COMPAT_BASE_URL")
    if not base_url:
        raise LLMError("llm.compat_base_url")
    if not model:
        raise LLMError("llm.needs_model", provider=provider)
    api_key = (api_key or app_settings.api_key(provider) or env(key_var)) if key_var else None
    if key_var and not api_key and provider != "openai_compat":
        raise LLMError("llm.needs_key", provider=provider, var=key_var)
    return OpenAICompatLLM(provider, model, base_url, api_key)
