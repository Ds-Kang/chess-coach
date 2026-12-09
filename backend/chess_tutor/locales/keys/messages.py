"""Short messages as keys: one `[key{parameters…}]` per key of `message_keys.MESSAGE_KEYS`.

The table is built from the key table, so a new key is drawn here too. A missing parameter raises `KeyError` and the
registry falls back (`locales.message`). Keys not in the key table are not drawn (None).
"""
from __future__ import annotations

from typing import Any, Callable

from ..message_keys import MESSAGE_KEYS
from .form import text


def _keyed(key: str, names: tuple[str, ...]) -> Callable[[dict], str]:
    def render(p: dict) -> str:
        return text(key, {name: p[name] for name in names})
    return render


MESSAGES: dict[str, Callable[[dict], str]] = {key: _keyed(key, names) for key, names in MESSAGE_KEYS.items()}
"""Key → function (params dict → `[key{…}]`)."""


def render(key: str, params: dict[str, Any]) -> str | None:
    entry = MESSAGES.get(key)
    return None if entry is None else entry(params)


__all__ = ["MESSAGES", "render"]
