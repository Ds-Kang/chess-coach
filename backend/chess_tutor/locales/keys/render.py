"""Line plans → key texts `[key{parameters…}]` (`form.py`); never calls an LLM. `card.select` decides what to say.
Sentence keys must be in `card.select.SENTENCES`, parameters in that table's order (a missing one is a `KeyError`).
Board block names are `card.motif_name{name=…}` and `card.positional_tag{tag=…,side=…}`. There is no length window
(`ANSWER_MIN`/`ANSWER_MAX` are 0 and infinity), so `fit_answer` always picks three pieces of evidence."""
from __future__ import annotations

import sys

from ...card import select as S
from .. import pack_common as P
from . import core
from .form import text

ANSWER_MIN = 0
ANSWER_MAX = sys.maxsize

SOURCE = "render_keys"


def say(plan: dict | None) -> str:
    """No plan gives `""`."""
    if not plan:
        return ""
    names = S.SENTENCES[plan["key"]]
    params = plan["params"]
    return text(plan["key"], {name: params[name] for name in names})


def render_line(plan: dict) -> dict:
    """Same key order as the Korean pack (contract)."""
    return P.line_dict(plan, say, lambda name: text("card.motif_name", {"name": name}),
                       lambda tag, side: text("card.positional_tag", {"tag": tag, "side": side}))


def render_fact_lines(factsheet: dict) -> list[dict]:
    return P.fact_lines(factsheet, render_line)


def render_answer(factsheet: dict, question: str | None = None) -> str:
    return P.answer(factsheet, say, ANSWER_MIN, ANSWER_MAX)


def render_template_event(factsheet: dict, question: str | None = None) -> dict:
    return P.template_event(render_answer(factsheet, question), factsheet, SOURCE)


def motif_sentence(factsheet, which: str) -> str | None:
    return P.optional_say(S.motif_sentence_plan(factsheet, which), say)


def positional_sentence(item: dict) -> str | None:
    return P.optional_say(S.positional_sentence_plan(item), say)


def positional_note(factsheet) -> str | None:
    return P.optional_say(S.positional_note_plan(factsheet), say)


def honesty_for_viewer(factsheet) -> str:
    """Same rule as the Korean pack's `render.honesty_for_viewer`, written with this pack's core hooks. No instruction on
    the sheet gives `""`."""
    judgement = S.get(factsheet, "engine", "judgement", default=None) or {}
    out = judgement.get("honesty_text") or ""
    if not out:
        return ""
    book = S.book_of(factsheet)
    if S.played_in_best_set(factsheet):
        return core.honesty({"key": "best_set", "params": {"book": book}})
    kind = S.decided_kind(judgement)
    if not S.viewer_moves(factsheet) and kind is not None:
        out = core.honesty({"key": "decided", "params": {"kind": kind, "score": S.negate(judgement.get("score_before")),
                                                         "mate": S.negate(judgement.get("mate_before"))}})
    if book is not None and not out.startswith("[core.honesty.book"):
        out += " " + text("coach.book", {"book": book})
    return out


def material_for_viewer(factsheet, material: dict | None) -> str:
    return P.material_for_viewer(factsheet, material, core.material)


def delta_for_viewer(factsheet, row: dict) -> tuple[str, str] | None:
    return P.delta_for_viewer(factsheet, row, core.delta_value)


__all__ = ["say", "render_line", "render_fact_lines", "render_answer", "render_template_event", "motif_sentence",
           "positional_sentence", "positional_note", "honesty_for_viewer", "material_for_viewer", "delta_for_viewer",
           "ANSWER_MIN", "ANSWER_MAX", "SOURCE"]
