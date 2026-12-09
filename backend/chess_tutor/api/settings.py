"""Settings page routes.

    GET    /api/settings                       -> {auto_sync, appearance, engine,
                                                   llm: {provider, model, source, removed}, providers: [...]}
    POST   /api/settings {auto_sync?, provider?, model?, use_env?, appearance?, engine_path?}   -> the same shape
    POST   /api/settings/keys/{provider} {key} -> the same shape (an empty key forgets it)
    POST   /api/settings/test/{provider}       -> {ok, models: [...], message}
    POST   /api/settings/engine/test {path}    -> {ok, name, message}

A key is written, never read back: the view has only `key_set`, `key_source` and the last four characters.
The connection test lists the provider's models. It never asks a model for text, so it costs no tokens. It runs only
when the user presses Test.

`engine_path` picks the user's own UCI engine (`null` goes back to the bundled Stockfish): an absolute path to an
existing file. The pools read it once at startup, so `engine.restart_needed` tells the page when the running engine is
not the saved one. The engine test starts the file, does the UCI handshake and quits it.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import httpx
from fastapi import APIRouter, Request
from pydantic import BaseModel

from .. import app_settings
from ..analysis.engine_probe import PROBE_TIMEOUT_S, ProbeError, probe_engine
from ..config import env, load_env
from ..locales import message
from .deps import get_state
from .errors import ApiError, bad_request

router = APIRouter(tags=["settings"])

TEST_TIMEOUT_S = 8.0
_OPENAI_SKIP = ("embedding", "tts", "whisper", "dall-e", "image", "audio", "realtime", "transcribe", "moderation",
                "search", "davinci", "babbage")


class SettingsBody(BaseModel):
    auto_sync: bool | None = None
    provider: str | None = None
    model: str | None = None
    use_env: bool = False
    appearance: dict[str, str | None] | None = None
    engine_path: str | None = None
    """Absent: unchanged. `null`: back to the bundled engine. A string: an absolute path to an existing file."""


class KeyBody(BaseModel):
    key: str = ""


class EngineTestBody(BaseModel):
    path: str = ""


def _provider(value: str | None) -> str:
    if value not in app_settings.PROVIDERS:
        raise bad_request("bad_provider", "error.bad_provider", params={"provider": str(value)})
    return value


def _engine_path(raw: str) -> str:
    """A path the user typed for their engine: absolute and an existing file, else a 400 with the reason."""
    path = app_settings.clean_engine_path(raw)
    if path is None:
        raise bad_request("bad_engine_path", "error.bad_engine_path.relative")
    if not Path(path).is_file():
        raise bad_request("bad_engine_path", "error.bad_engine_path.missing")
    return path


def _engine_runtime(request: Request) -> tuple[str | None, dict | None]:
    """What this server started with: the saved path it read, and the engine it runs (None without engines)."""
    state = get_state(request)
    engines = state.engines
    active = None
    if engines is not None:
        exe = getattr(engines, "exe", None)
        active = {"path": str(exe) if exe else None, "name": getattr(engines, "name", None),
                  "custom": bool(getattr(engines, "custom", False))}
    return state.engine_requested, active


@router.get("/settings")
async def get_settings_view(request: Request) -> dict:
    return await asyncio.to_thread(app_settings.public_view, _engine_runtime(request))


@router.post("/settings")
async def update_settings(body: SettingsBody, request: Request) -> dict:
    provider = _provider(body.provider) if body.provider is not None and not body.use_env else None
    engine_given = "engine_path" in body.model_fields_set
    engine_path = _engine_path(body.engine_path) if engine_given and body.engine_path is not None else None
    runtime = _engine_runtime(request)

    def run() -> dict:
        app_settings.update(auto_sync=body.auto_sync, provider=provider, model=body.model, clear_llm=body.use_env,
                            appearance=body.appearance, engine_path=engine_path,
                            clear_engine=engine_given and body.engine_path is None)
        return app_settings.public_view(runtime)

    return await asyncio.to_thread(run)


@router.post("/settings/keys/{provider}")
async def set_key(provider: str, body: KeyBody, request: Request) -> dict:
    provider = _provider(provider)
    if not app_settings.PROVIDERS[provider]:
        raise bad_request("bad_provider", "error.bad_provider", params={"provider": provider})
    runtime = _engine_runtime(request)

    def run() -> dict:
        app_settings.set_key(provider, body.key.strip() or None)
        return app_settings.public_view(runtime)

    return await asyncio.to_thread(run)


def _fail(key: str, **params) -> dict:
    return {"ok": False, "models": [], "message": message(key, **params)}


def _list_models(provider: str) -> dict:
    """Blocking, so run it in a thread. Network only to the provider being tested."""
    if provider == "ollama":
        load_env()
        url, headers = env("OLLAMA_BASE_URL", "http://localhost:11434").rstrip("/") + "/api/tags", {}
    else:
        key = app_settings.api_key(provider)
        if not key:
            return _fail("llm.test.no_key")
        if provider == "anthropic":
            url = "https://api.anthropic.com/v1/models?limit=100"
            headers = {"x-api-key": key, "anthropic-version": "2023-06-01"}
        elif provider == "gemini":
            url = "https://generativelanguage.googleapis.com/v1beta/openai/models"
            headers = {"Authorization": f"Bearer {key}"}
        else:
            url = "https://api.openai.com/v1/models"
            headers = {"Authorization": f"Bearer {key}"}

    try:
        response = httpx.get(url, headers=headers, timeout=TEST_TIMEOUT_S)
    except httpx.HTTPError as e:
        return _fail("llm.test.unreachable", detail=type(e).__name__)
    if response.status_code in (401, 403):
        return _fail("llm.test.auth")
    if response.status_code >= 400:
        return _fail("llm.test.status", status=response.status_code)
    try:
        payload = response.json()
    except ValueError:
        return _fail("llm.test.status", status=response.status_code)

    if provider == "ollama":
        models = [m.get("name") for m in payload.get("models", []) if isinstance(m, dict)]
    else:
        models = [m.get("id") for m in payload.get("data", []) if isinstance(m, dict)]
    models = sorted({m.removeprefix("models/") for m in models if isinstance(m, str) and m})
    if provider == "openai":
        models = [m for m in models if not any(word in m for word in _OPENAI_SKIP)]
    return {"ok": True, "models": models, "message": message("llm.test.ok")}


@router.post("/settings/test/{provider}")
async def test_provider(provider: str) -> dict:
    return await asyncio.to_thread(_list_models, _provider(provider))


def _test_engine(raw: str) -> dict:
    """Blocking, so run it in a thread. Starts the file, does the UCI handshake and quits it (`probe_engine`)."""
    try:
        path = _engine_path(raw)
    except ApiError as e:
        return {"ok": False, "name": None, "message": e.message}
    try:
        name = probe_engine(path, timeout=PROBE_TIMEOUT_S)
    except ProbeError as e:
        if e.reason == "spawn":
            text = message("engine.test.spawn", detail=e.detail or "?")
        elif e.reason == "timeout":
            text = message("engine.test.timeout", seconds=f"{PROBE_TIMEOUT_S:g}")
        else:
            text = message("engine.test.not_uci")
        return {"ok": False, "name": None, "message": text}
    text = message("engine.test.ok", name=name) if name else message("engine.test.ok_unnamed")
    return {"ok": True, "name": name, "message": text}


@router.post("/settings/engine/test")
async def test_engine(body: EngineTestBody) -> dict:
    return await asyncio.to_thread(_test_engine, body.path)
