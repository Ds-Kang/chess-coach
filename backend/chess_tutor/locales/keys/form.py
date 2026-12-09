"""The one text shape of the `keys` pseudo-locale: keys and parameters written as is. Every text of the pack has it.

    text      := "[" sentence "]"
    sentence  := key | key "{" parameter ("," parameter)* "}"
    parameter := name "=" value
    value     := sentence | JSON scalar | "[" (value ("," value)*)? "]" | "{" (JSON string ":" value ("," …)*)? "}"
    key       := [a-z][a-z0-9_]*("." [a-z0-9_]+)*

- Examples: `[error.bad_ply{total=7}]`, `[honesty.drop{label="mistake",drop=1.53}]`,
  `[why{parts=[why.reply{san="Nf3",mover="me",reply="e5"}]}]`.
- Parameters follow the order of the key tables (`card.select.SENTENCES`, `message_keys.MESSAGE_KEYS`, a hook's
  argument order). Without parameters there are no braces (`[error.bad_fen]`).
- A sentence inside a sentence (a value of shape `{key, params}`) is written as is, without brackets. Keys start with a
  lowercase ASCII letter and are not `true`, `false` or `null`, so they cannot be confused with JSON values.
- Strings are written as JSON with non-ASCII kept as is (`ensure_ascii=False`). Korean written by another layer
  (`LLMError` sentences etc.) that leaks in must be visible — hiding it as `\\uXXXX` would fool the "no Hangul" check.
- `parse()` reads this shape back into (key, parameters), also when several texts are joined (`[a][b]`, `[a] [b]`).
"""
from __future__ import annotations

import json
import re
from typing import Any, Mapping

KEY_RE = re.compile(r"[a-z][a-z0-9_]*(?:\.[a-z0-9_]+)*")
"""Key shape. The key tables (`SENTENCES`, `MESSAGE_KEYS`) and hook names (`core.label` …) all have this shape."""

_LITERALS = ("true", "false", "null")


def _is_sentence(value: Any) -> bool:
    return (isinstance(value, Mapping) and set(value) == {"key", "params"} and isinstance(value["key"], str)
            and KEY_RE.fullmatch(value["key"]) is not None and isinstance(value["params"], Mapping))


def value(v: Any) -> str:
    """A sentence gets the sentence shape, anything else JSON (non-ASCII kept as is)."""
    if _is_sentence(v):
        return sentence(v["key"], v["params"])
    if isinstance(v, Mapping):
        return "{" + ",".join(f"{json.dumps(str(k), ensure_ascii=False)}:{value(x)}" for k, x in v.items()) + "}"
    if isinstance(v, (list, tuple)):
        return "[" + ",".join(value(x) for x in v) + "]"
    if v is None or isinstance(v, (bool, int, float, str)):
        return json.dumps(v, ensure_ascii=False)
    return json.dumps(str(v), ensure_ascii=False)


def sentence(key: str, params: Mapping[str, Any] | None = None) -> str:
    """A sentence without brackets: `key` or `key{name=value,…}`. Parameters keep the order they were given in."""
    if not KEY_RE.fullmatch(key) or key in _LITERALS:
        raise ValueError(f"not a key: {key!r}")
    if not params:
        return key
    return key + "{" + ",".join(f"{name}={value(v)}" for name, v in params.items()) + "}"


def text(key: str, params: Mapping[str, Any] | None = None) -> str:
    """`[key{…}]`."""
    return f"[{sentence(key, params)}]"


# Reading (for tests and tools)

_NAME_RE = re.compile(r"[a-z_][a-z0-9_]*")
_DECODER = json.JSONDecoder()


class _Reader:
    def __init__(self, src: str) -> None:
        self.src, self.at = src, 0

    def peek(self) -> str:
        return self.src[self.at] if self.at < len(self.src) else ""

    def take(self, char: str) -> None:
        if self.peek() != char:
            raise ValueError(f"expected {char!r} at {self.at} in {self.src!r}")
        self.at += 1

    def match(self, pattern: re.Pattern) -> str:
        found = pattern.match(self.src, self.at)
        if not found:
            raise ValueError(f"expected {pattern.pattern} at {self.at} in {self.src!r}")
        self.at = found.end()
        return found.group(0)

    def sentence(self) -> dict:
        key = self.match(KEY_RE)
        params: dict[str, Any] = {}
        if self.peek() == "{":
            self.take("{")
            while True:
                name = self.match(_NAME_RE)
                self.take("=")
                params[name] = self.value()
                if self.peek() == ",":
                    self.at += 1
                    continue
                break
            self.take("}")
        return {"key": key, "params": params}

    def value(self) -> Any:
        char = self.peek()
        if char == "[":
            self.at += 1
            items: list[Any] = []
            while self.peek() != "]":
                items.append(self.value())
                if self.peek() == ",":
                    self.at += 1
            self.take("]")
            return items
        if char == "{":
            self.at += 1
            obj: dict[str, Any] = {}
            while self.peek() != "}":
                name, self.at = _DECODER.raw_decode(self.src, self.at)
                self.take(":")
                obj[name] = self.value()
                if self.peek() == ",":
                    self.at += 1
            self.take("}")
            return obj
        if char.islower() and not any(self.src.startswith(lit, self.at) for lit in _LITERALS):
            return self.sentence()
        found, self.at = _DECODER.raw_decode(self.src, self.at)
        return found


def parse(src: str) -> list[dict]:
    """Text(s) → `[{key, params}, …]`. Whitespace between texts is skipped. A malformed shape raises `ValueError`."""
    reader = _Reader(src)
    out: list[dict] = []
    while True:
        while reader.peek() == " ":
            reader.at += 1
        if not reader.peek():
            return out
        reader.take("[")
        out.append(reader.sentence())
        reader.take("]")


__all__ = ["KEY_RE", "value", "sentence", "text", "parse"]
