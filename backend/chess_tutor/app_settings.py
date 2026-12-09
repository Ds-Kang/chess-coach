"""Settings from the Settings page in `app_settings.json` next to the DB (`auto_sync`, `llm`, `appearance`,
`engine_path`; an unset `llm` falls back to `.env`). API keys live in a separate `secrets.json` (a copied settings file
or DB carries no key), DPAPI-encrypted on Windows (stored plain where DPAPI is unavailable or fails); a key there
wins over `.env` and goes to the provider constructors, never into `os.environ` (children inherit it). `public_view()`
gives only set / source / last four characters."""
from __future__ import annotations

import base64
import json
import logging
import os
import re
import sys
import threading
from pathlib import Path

from .config import env, load_env

log = logging.getLogger(__name__)

FILE_NAME = "app_settings.json"
SECRETS_NAME = "secrets.json"

PROVIDERS: dict[str, str | None] = {
    "anthropic": "ANTHROPIC_API_KEY",
    "gemini": "GEMINI_API_KEY",
    "openai": "OPENAI_API_KEY",
    "ollama": None,
}
"""Providers the Settings page offers -> the `.env` variable holding their key (None: no key)."""

REMOVED_PROVIDERS = frozenset({"claude_code"})
"""Provider ids a settings file or `.env` may name that the app does not offer. They count as no choice, and the coach
and the Settings page say so (`llm.provider_removed`) instead of quietly trying another provider."""

APPEARANCE_KEYS = ("preset", "bg", "board", "accent")
_APPEARANCE_ID = re.compile(r"[a-z][a-z0-9_-]{0,23}")
ENGINE_PATH_MAX = 1024

_lock = threading.Lock()


def settings_path() -> Path:
    from .settings import get_settings
    return get_settings().db_path.parent / FILE_NAME


def secrets_path() -> Path:
    return settings_path().with_name(SECRETS_NAME)


def _dpapi(data: bytes, protect: bool) -> bytes | None:
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    blob_in, blob_out = Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    if not fn(ctypes.byref(blob_in), None, None, None, None, 0x1, ctypes.byref(blob_out)):  # UI_FORBIDDEN
        return None
    try:
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        kernel32.LocalFree(blob_out.pbData)


def _seal(key: str) -> str:
    sealed = _dpapi(key.encode("utf-8"), True)
    return "dpapi:" + base64.b64encode(sealed).decode("ascii") if sealed else "plain:" + key


def _open(value: str) -> str | None:
    if value.startswith("plain:"):
        return value[6:] or None
    if value.startswith("dpapi:"):
        try:
            raw = _dpapi(base64.b64decode(value[6:]), False)
        except ValueError:
            raw = None
        return raw.decode("utf-8") if raw else None
    return None


def _load_keys() -> dict[str, str]:
    try:
        raw = json.loads(secrets_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        log.warning("Could not read %s. No saved API keys.", SECRETS_NAME)
        return {}
    keys = raw.get("keys") if isinstance(raw, dict) else None
    if not isinstance(keys, dict):
        return {}
    out = {}
    for provider, value in keys.items():
        if PROVIDERS.get(provider) and isinstance(value, str) and (key := _open(value)):
            out[provider] = key
    return out


def _write(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
    if sys.platform != "win32":
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def _defaults() -> dict:
    return {"auto_sync": True, "llm": {"provider": None, "model": None}, "llm_removed": None,
            "appearance": _clean_appearance(None), "engine_path": None, "keys": {}}


def clean_engine_path(raw: object) -> str | None:
    """A trimmed absolute path string, else None (bundled). Quotes are dropped (Windows "Copy as path" adds them).
    Existence is checked on save and at startup, not here, so a briefly missing file does not erase the choice."""
    if not isinstance(raw, str):
        return None
    path = raw.strip().strip('"').strip()
    if not path or len(path) > ENGINE_PATH_MAX or "\0" in path or not os.path.isabs(path):
        return None
    return path


def same_path(a: str | None, b: str | None) -> bool:
    """Two engine choices are the same (None = bundled). Case and separators follow the OS."""
    if a is None or b is None:
        return a is b
    return os.path.normcase(os.path.normpath(a)) == os.path.normcase(os.path.normpath(b))


def _clean_appearance(raw: object) -> dict:
    """Keep only the four known fields, each a short lowercase id or None (the frontend owns the list of options)."""
    src = raw if isinstance(raw, dict) else {}
    return {k: v if isinstance(v := src.get(k), str) and _APPEARANCE_ID.fullmatch(v) else None
            for k in APPEARANCE_KEYS}


def load() -> dict:
    data = _defaults()
    data["keys"] = _load_keys()
    try:
        raw = json.loads(settings_path().read_text(encoding="utf-8"))
    except FileNotFoundError:
        return data
    except (OSError, ValueError):
        log.warning("Could not read %s. Using the defaults.", FILE_NAME)
        return data
    if not isinstance(raw, dict):
        return data
    if isinstance(raw.get("auto_sync"), bool):
        data["auto_sync"] = raw["auto_sync"]
    llm = raw.get("llm")
    if isinstance(llm, dict):
        provider = llm.get("provider")
        if provider in PROVIDERS:
            data["llm"]["provider"] = provider
            model = llm.get("model")
            data["llm"]["model"] = model.strip() if isinstance(model, str) and model.strip() else None
        elif provider in REMOVED_PROVIDERS:
            data["llm_removed"] = provider
    data["appearance"] = _clean_appearance(raw.get("appearance"))
    data["engine_path"] = clean_engine_path(raw.get("engine_path"))
    return data


def _save(data: dict) -> None:
    """The plain settings only; keys go through `set_key`. A removed provider stays saved until the user picks another
    one, so the Settings page keeps saying why the coach has none."""
    llm = data["llm"]
    if not llm["provider"] and data["llm_removed"]:
        llm = {"provider": data["llm_removed"], "model": None}
    _write(settings_path(), {"auto_sync": data["auto_sync"], "llm": llm, "appearance": data["appearance"],
                             "engine_path": data["engine_path"]})


def update(*, auto_sync: bool | None = None, provider: str | None = None, model: str | None = None,
           clear_llm: bool = False, appearance: dict | None = None, engine_path: str | None = None,
           clear_engine: bool = False) -> dict:
    """Change the plain settings. `provider` must be in `PROVIDERS`; `clear_llm` goes back to `.env`; `appearance`
    replaces the whole choice; `engine_path` (validated by the route) picks the user's engine, `clear_engine` the
    bundled one."""
    with _lock:
        data = load()
        if auto_sync is not None:
            data["auto_sync"] = auto_sync
        if appearance is not None:
            data["appearance"] = _clean_appearance(appearance)
        if clear_engine:
            data["engine_path"] = None
        elif engine_path is not None:
            data["engine_path"] = clean_engine_path(engine_path)
        if clear_llm:
            data["llm"], data["llm_removed"] = {"provider": None, "model": None}, None
        elif provider is not None:
            data["llm"], data["llm_removed"] = {"provider": provider, "model": (model or "").strip() or None}, None
        _save(data)
        return data


def set_key(provider: str, key: str | None) -> None:
    """Store (or with None, forget) the key typed for `provider`."""
    with _lock:
        keys = _load_keys()
        if key:
            keys[provider] = key
        else:
            keys.pop(provider, None)
        _write(secrets_path(), {"v": 1, "keys": {p: _seal(k) for p, k in keys.items()}})


def api_key(provider: str, data: dict | None = None) -> str | None:
    """The key to use: the one typed on the page, else the `.env` variable."""
    data = data if data is not None else load()
    key = data["keys"].get(provider)
    if key:
        return key
    var = PROVIDERS.get(provider)
    if not var:
        return None
    load_env()
    return env(var) or None


def engine_path() -> str | None:
    """The saved engine choice (None = bundled); read once at startup, so a change applies on the next start."""
    return load()["engine_path"]


def engine_view(saved: str | None, started_with: str | None, active: dict | None) -> dict:
    """`engine` in `GET /api/settings`: `path` = saved choice (None = bundled); `active` = `{path, name, custom}` of the
    running engine or None; `fallback` = the saved custom engine was read at startup (`started_with`) but could not be
    used, so the bundled one runs; `restart_needed` = the saved choice differs from the running one (not set with
    `fallback`, which already says what happened)."""
    fallback = (started_with is not None and active is not None and not active.get("custom")
                and same_path(saved, started_with))
    running = started_with if active is None or active.get("custom") else None
    return {"path": saved, "active": active,
            "restart_needed": not fallback and not same_path(saved, running),
            "fallback": fallback}


def llm_effective(data: dict | None = None) -> dict:
    """The provider the coach uses: `{provider, model, source, removed}`. The Settings page choice (`source` "settings"),
    else `LLM_PROVIDER` / `LLM_MODEL` from `.env` (`source` "env", ollama when unset). `removed` names a provider from
    `REMOVED_PROVIDERS` that the page or `.env` still names; `provider` is then None, unless `.env` names a valid one
    under a removed page choice. The implicit ollama default is not used then: the user picked a cloud model, and a
    local one that is likely not installed would fail with a less clear message."""
    data = data if data is not None else load()
    provider, model = data["llm"]["provider"], data["llm"]["model"]
    if provider:
        return {"provider": provider, "model": model, "source": "settings", "removed": None}
    load_env()
    removed = data["llm_removed"]
    named = (env("LLM_PROVIDER") or "").strip().lower()
    if named in REMOVED_PROVIDERS:
        return {"provider": None, "model": None, "source": "env", "removed": removed or named}
    if not named and removed:
        return {"provider": None, "model": None, "source": "env", "removed": removed}
    return {"provider": named or "ollama", "model": env("LLM_MODEL"), "source": "env", "removed": removed}


def _hint(key: str) -> str:
    return key[-4:] if len(key) >= 12 else ""


def public_view(engine_runtime: tuple[str | None, dict | None] = (None, None)) -> dict:
    """`GET /api/settings`; never contains a whole key. `engine_runtime` = (saved engine path the server read at startup,
    the active engine or None), see `engine_view`."""
    data = load()
    load_env()
    providers = []
    for provider, var in PROVIDERS.items():
        entry: dict = {"id": provider, "needs_key": var is not None, "key_set": False, "key_source": None,
                       "key_hint": ""}
        if var:
            typed = data["keys"].get(provider)
            from_env = env(var)
            key = typed or from_env
            if key:
                entry.update(key_set=True, key_source="settings" if typed else "env", key_hint=_hint(key))
        providers.append(entry)
    return {"auto_sync": data["auto_sync"],
            "appearance": data["appearance"],
            "engine": engine_view(data["engine_path"], *engine_runtime),
            "llm": llm_effective(data),
            "providers": providers}
