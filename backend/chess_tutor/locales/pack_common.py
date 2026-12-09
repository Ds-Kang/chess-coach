"""Glue the locale packs' card renderers (`ko`, `en`, `keys`) share; language-neutral, never calls an LLM. Each pack passes
its own sentence writer (`say`) and naming functions; this module only shapes the results, so every pack keeps the same
structure and key order."""
from __future__ import annotations

import contextlib
from contextvars import ContextVar
from typing import Any, Callable, Iterator, Mapping, Sequence

from ..card import select as S

Say = Callable[[dict | None], str]

_VIEWER_KNOWN: ContextVar[bool] = ContextVar("pack_viewer_known", default=True)


@contextlib.contextmanager
def viewing(factsheet: dict) -> Iterator[None]:
    """While a sheet's screen text is written: whether its owner's colour is known (`select.viewer_known`). When it is
    not, the viewer is White and a pack names the sides by colour instead of "me"/"opponent"."""
    token = _VIEWER_KNOWN.set(S.viewer_known(factsheet))
    try:
        yield
    finally:
        _VIEWER_KNOWN.reset(token)


def viewer_known() -> bool:
    """See `viewing`; True outside it (the coach FACTS keep the viewer's "me"/"opponent")."""
    return _VIEWER_KNOWN.get()


def question_focus(question: str | None, words: Sequence[tuple[str, Sequence[str]]]) -> str | None:
    """The `select.ANSWER_FOCUS` a question asks for: the first `(focus, words)` entry with a word in the question
    (lower-cased), else None (the default order)."""
    text = (question or "").lower()
    for focus, cues in words:
        if any(cue in text for cue in cues):
            return focus
    return None


def line_dict(plan: dict, say: Say, motif_name: Callable[[str], str],
              tag_name: Callable[[str, str], str]) -> dict:
    """A fact panel line `{kind, text, squares[], moves[]}` (+ `motif`, `positional`); the key order is part of the contract."""
    out = {"kind": plan["kind"], "text": say(plan), "squares": plan["squares"], "moves": plan["moves"]}
    motif = plan.get("motif")
    if motif is not None:
        out["motif"] = {"which": motif["which"], "key": motif["key"], "name": motif_name(motif["name"]),
                        "semantic": motif["semantic"], "base": motif["base"], "pre_uci": motif["pre_uci"],
                        "move_uci": motif["move_uci"], "move_san": motif["move_san"],
                        "piece_square": motif["piece_square"], "target_squares": motif["target_squares"]}
    positional = plan.get("positional")
    if positional is not None:
        out["positional"] = {"key": positional["key"], "owner": positional["owner"], "favours": positional["favours"],
                             "tag": tag_name(positional["tag"], positional["tag_side"]),
                             "semantic": positional["semantic"], "basis": positional["basis"],
                             "marks": positional["marks"]}
    return out


def fact_lines(factsheet: dict, render_line: Callable[[dict], dict]) -> list[dict]:
    with viewing(factsheet):
        return [render_line(plan) for plan in S.fact_line_plans(factsheet)]


def optional_say(plan: dict | None, say: Say) -> str | None:
    return say(plan) if plan else None


def answer(factsheet: dict, say: Say, lo: int, hi: int, focus: str | None = None) -> str:
    plan = S.answer_plan(factsheet, focus)
    with viewing(factsheet):
        return S.fit_answer(" ".join(say(part) for part in plan["head"]), [say(e) for e in plan["evidence"]],
                            say(plan["principle"]), say(plan["next"]), lo, hi)


def template_event(text: str, factsheet: dict, source: str) -> dict:
    return {"text": text, "source": source, "schema": factsheet.get("schema")}


# Coach FACTS sentences: mover's side → viewer's side (`coach_prompt.trim_facts`); without structured values nothing is said.

def honesty_for_viewer(factsheet, *, best_set_text: str, decided_text: Callable[[str, Any, Any], str],
                       book_marker: str, book_suffix: Callable[[dict], str]) -> str:
    """The honesty instruction from the viewer's side; only the decided-position sentence has a side. A best-set move gets
    `best_set_text`, an opponent's decided move `decided_text(kind, score, mate)` with the score flipped; a book move
    gets `book_suffix(book)` unless the text contains `book_marker`."""
    judgement = S.get(factsheet, "engine", "judgement", default=None) or {}
    text = judgement.get("honesty_text") or ""
    kind = S.decided_kind(judgement)
    if text and S.played_in_best_set(factsheet):
        text = best_set_text
    elif text and not S.viewer_moves(factsheet) and kind is not None:
        text = decided_text(kind, S.negate(judgement.get("score_before")), S.negate(judgement.get("mate_before")))
    book = S.book_of(factsheet)
    if text and book is not None and book_marker not in text:
        text += book_suffix(book)
    return text


def material_for_viewer(factsheet, material: dict | None, material_text: Callable[[int], str]) -> str:
    """`features.*.material` from the viewer's side (`material_text(diff)` for the opponent's move); `""` if it cannot be built."""
    material = material or {}
    if S.viewer_moves(factsheet):
        return material.get("text") or ""
    diff = material.get("diff")
    if not isinstance(diff, (int, float)):
        return ""
    return material_text(-int(diff))


def delta_for_viewer(factsheet, row: dict, delta_text: Callable[..., str]) -> tuple[str, str] | None:
    """The (best, played) texts of one delta row from the viewer's side; None if they cannot be built."""
    if S.viewer_moves(factsheet):
        pair = (row.get("best"), row.get("played"))
        return pair if all(pair) else None
    best, played = row.get("best_data"), row.get("played_data")
    if not isinstance(best, dict) or not isinstance(played, dict):
        return None
    feature = row.get("feature") or ""
    pair = (delta_text(feature, best, mover_is_viewer=False), delta_text(feature, played, mover_is_viewer=False))
    return pair if all(pair) else None


def render_message(table: Mapping[str, Any], key: str, params: dict[str, Any]) -> str | None:
    """An entry is a `str.format` template or a function of the params; None for a key the pack lacks."""
    entry = table.get(key)
    if entry is None:
        return None
    return entry(params) if callable(entry) else entry.format(**params)


__all__ = ["viewing", "viewer_known", "question_focus", "line_dict", "fact_lines", "optional_say", "answer", "template_event", "honesty_for_viewer",
           "material_for_viewer", "delta_for_viewer", "render_message"]
