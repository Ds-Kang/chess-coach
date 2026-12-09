"""The coach prompt text as keys. Exports **all** names of `locales.COACH_TEXT`.

All coach text prints keys (`docs/I18N.md`). The `keys` locale is not meant for people or a real LLM; it shows that
every byte of the prompt comes from the pack (it only runs with the fake LLM). The FACTS sentences (`motif_sentence`
…) are the card renderer's functions as is.
"""
from __future__ import annotations

from .form import text
from .render import (delta_for_viewer, honesty_for_viewer, material_for_viewer, motif_sentence, positional_note,
                     positional_sentence)


def system_prompt() -> str:
    return text("coach.system_prompt")


def score_note() -> str:
    return text("coach.score_note")


def best_set_note() -> str:
    return text("coach.best_set_note")


def best_set_label() -> str:
    return text("coach.best_set_label")


def no_drop() -> str:
    return text("coach.no_drop")


def format_drop(drop: float | None) -> str:
    return text("coach.format_drop", {"drop": drop})


def motif_name(motif: str) -> str:
    return text("coach.motif_name", {"motif": motif})


def principle(key: str) -> str:
    return text("coach.principle", {"key": key})


__all__ = ["system_prompt", "score_note", "best_set_note", "best_set_label", "no_drop", "format_drop", "motif_name",
           "principle", "motif_sentence", "positional_sentence", "positional_note", "honesty_for_viewer",
           "material_for_viewer", "delta_for_viewer"]
