"""The analysis core's human-readable fields as keys. Exports every function of `locales.CoreText`.

The key is `core.<hook name>` and the arguments are the parameters. Hooks taking a `{key, params}` shape, like the
honesty reason, append that key (`core.honesty.<reason key>`). Pieces are written with python-chess names
(`"knight"`) — easier to read than an integer (2).
"""
from __future__ import annotations

from typing import Any

import chess

from .form import text


def label(label: Any) -> str:
    return text("core.label", {"label": label})


def honesty(reason: dict) -> str:
    return text(f"core.honesty.{reason['key']}", reason["params"])


def piece(piece_type: int) -> str:
    return text("core.piece", {"piece": chess.piece_name(piece_type)})


def castled(state: Any) -> str:
    return text("core.castled", {"state": state})


def material(diff: int) -> str:
    return text("core.material", {"diff": diff})


def worst_reason(mobility: int, max_mobility: int, blockers: list[str]) -> str:
    return text("core.worst_reason", {"mobility": mobility, "max_mobility": max_mobility, "blockers": blockers})


def feature(key: str) -> str:
    return text("core.feature", {"feature": key})


def delta_value(feature: str, data: dict, *, mover_is_viewer: bool = True) -> str:
    return text("core.delta_value", {"feature": feature, "data": data, "mover_is_viewer": mover_is_viewer})


def delta_basis() -> str:
    return text("core.delta_basis")


__all__ = ["label", "honesty", "piece", "castled", "material", "worst_reason", "feature", "delta_value",
           "delta_basis"]
