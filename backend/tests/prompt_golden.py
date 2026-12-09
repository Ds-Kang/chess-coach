"""Snapshot corpus of the coach prompt (system prompt and user message: history + FACTS + QUESTION), frozen per case
(`tests/test_prompt_golden.py`). No LLM, engine or DB. Most sheets are the card golden's frozen sheets, by name; the two
finished games are composed here (`COMPOSED`). `python -m tests.prompt_golden [--write] [--locale en]`; rewrite this
snapshot too after regenerating the card golden's sheets.
"""
from __future__ import annotations

import argparse
import copy
import json
import sys
from pathlib import Path
from typing import Any

from tests import card_corpus as CC

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "prompt_golden.json"
FIXTURES = {"ko": FIXTURE, "en": FIXTURE.with_name("prompt_golden_en.json")}
"""Locale → snapshot file. English uses the card golden sheets built in English and an English question and history."""

QUESTION = "이 수가 왜 나빠요?"
QUESTIONS = {"ko": QUESTION, "en": "Why is this move bad?"}

HISTORY = [
    ("user", "이 수 괜찮았어요?"),
    ("assistant", "평가가 조금 떨어졌어요. 최선은 엔진이 고른 수예요."),
]
"""Two turns added to the cases with recent history (checks the prompt prepends the history as is)."""

HISTORIES = {"ko": HISTORY, "en": [
    ("user", "Was this move okay?"),
    ("assistant", "The eval dropped a little. The best move is the one the engine picked."),
]}

CARD_CASES: list[tuple[str, str]] = [
    # (card golden case, what it covers)
    ("hanging_moved_into_attack", "my move, White, hanging-piece refutation"),
    ("hanging_moved_into_attack_seen_by_opponent", "the opponent's move (viewer ≠ mover)"),
    ("refuted_fork", "Black game, fork refutation and principle (habit)"),
    ("refuted_pin_existing", "White views Black's move, pin and weakness"),
    ("motif_fork_single_target", "Black, a fork with one target"),
    ("positional_passed_pawn_mine", "the opponent views Black's move, passed pawn"),
    ("missed_fork_seen_by_opponent", "a fork the opponent missed"),
    ("missed_back_rank_mate", "missed back-rank mate"),
    ("refuted_threatens_mate", "mate-threat refutation + missed piece, two weaknesses"),
    ("refuted_mate", "mate refutation"),
    ("motif_double_check", "double-check motif"),
    ("quiet_line_positional_note", "no-material line sentence (note)"),
    ("positional_king_queen_named", "king-shelter weakness (queen named)"),
    ("positional_weak_isolated_seen_by_owner", "isolated pawn, opponent's view"),
    ("positional_outpost_bishop", "outpost, opponent's view"),
    ("claimed_draw_saved_me", "a game saved by a claimed draw"),
    ("claimed_draw_saved_seen_by_winner", "the saved draw seen by the side that was winning"),
    ("claimed_draw_gave_up", "a winning game given up by claiming a draw"),
    ("allowed_draw_fifty_seen_by_claimer", "an allowed draw (fifty moves), opponent's view"),
    ("coach_clock_and_counterfactual", "counterfactual and clock"),
    ("best_set_not_first", "best set (not line 1)"),
    ("old_sheet_best_set_recomputed", "old sheet, best set recomputed"),
    ("played_equal_first_line", "played move equal to line 1"),
    ("second_line_above_first", "stale line"),
    ("book_mistake", "opening theory move that is a mistake"),
    ("winning_decided_seen_by_opponent", "decided game, opponent's view"),
    ("losing_unjudged_viewer_unknown", "judgement withheld, owner unknown"),
    ("old_sheet_delta_without_data", "old sheet, no comparison table from the opponent's view"),
    ("old_sheet_without_fen", "old sheet without a FEN"),
    ("partial_without_engine", "partial sheet without an engine"),
]

COMPOSED: dict[str, tuple[str, dict]] = {
    # name → (what it covers, `card_corpus.scripted` args). Hand-built position: White Kg1 Ra1, Black Kg8 f7 g7 h7.
    "terminal_mate_delivered": ("the game's last move is mate (the game ended after the move)",
                                {"fen": "6k1/5ppp/8/8/8/8/8/R5K1 w - - 0 1", "played": "Ra8#",
                                 "base": [("Ra8#", "M1"), ("Kf1", 0.0)]}),
    "terminal_board": ("a finished board (the mated side to move, no legal moves)",
                       {"fen": "R5k1/5ppp/8/8/8/8/8/6K1 b - - 1 1", "played": None, "base": []}),
}

WITH_HISTORY = {"hanging_moved_into_attack", "refuted_fork", "coach_clock_and_counterfactual"}


def _composed_sheet(name: str, locale: str = "ko") -> dict:
    args = dict(COMPOSED[name][1])
    with CC.built_under(locale):
        sheet = CC.scripted(args.pop("fen"), args.pop("played"), **args)
    return json.loads(json.dumps(sheet, ensure_ascii=False))        # the shape the UI receives (one JSON round trip)


def _history(name: str, locale: str = "ko") -> list:
    from chess_tutor.llm.base import Message
    return [Message(role, text) for role, text in HISTORIES[locale]] if name in WITH_HISTORY else []


def _messages(sheet: dict, history: list, question: str, locale: str = "ko") -> list[dict]:
    from chess_tutor.llm.coach_prompt import build_messages
    return [{"role": m.role, "content": m.content}
            for m in build_messages(list(history), copy.deepcopy(sheet), question, locale)]


def system_prompt(locale: str = "ko") -> str:
    from chess_tutor.llm import coach_prompt
    return coach_prompt.system_prompt(locale)


def sheet_of(name: str, frozen: dict[str, dict], locale: str = "ko") -> dict:
    """The case's fact sheet: the one in `frozen` (this snapshot's composed sheets), else the one frozen in that
    locale's card golden file."""
    if name in frozen:
        return frozen[name]
    return CC.load_fixture(name, locale)["sheet"]


def build(frozen: dict[str, dict] | None = None, locale: str = "ko") -> dict:
    """The whole snapshot; with `frozen` finished-game sheets those are used, otherwise they are rebuilt in `locale`."""
    sheets = dict(frozen) if frozen is not None else {name: _composed_sheet(name, locale) for name in COMPOSED}
    cases: dict[str, Any] = {}
    names = [(name, covers) for name, covers in CARD_CASES] + [(name, COMPOSED[name][0]) for name in COMPOSED]
    for name, covers in names:
        history = _history(name, locale)
        base = QUESTIONS[locale]
        question = f"  {base}\n" if name == "refuted_fork" else base      # surrounding whitespace is stripped
        cases[name] = {
            "covers": covers,
            "sheet": "composed" if name in COMPOSED else "card_golden",
            "question": question,
            "messages": _messages(sheet_of(name, sheets, locale), history, question, locale),
        }
    return {"system": system_prompt(locale), "composed_sheets": sheets, "cases": cases}


def facts(case: dict) -> dict:
    content = case["messages"][-1]["content"]
    head, _, rest = content.partition("\n")
    assert head == "FACTS", head
    return json.loads(rest.split("\n\nQUESTION\n", 1)[0])


def dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def dump_fixture(fixture: dict) -> str:
    """File layout: system prompt in one field, one line per case and sheet, so a changed case is a one-line diff."""
    rows = [f' "system": {dump(fixture["system"])}']
    sheets = ",\n".join(f"  {dump(k)}: {dump(v)}" for k, v in fixture["composed_sheets"].items())
    rows.append(' "composed_sheets": {\n' + sheets + "\n }")
    cases = ",\n".join(f"  {dump(k)}: {dump(v)}" for k, v in fixture["cases"].items())
    rows.append(' "cases": {\n' + cases + "\n }")
    return "{\n" + ",\n".join(rows) + "\n}\n"


def load_fixture(locale: str = "ko") -> dict:
    return json.loads(FIXTURES[locale].read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="코치 프롬프트 스냅숏 다시 만들기(일부러 바꿀 때만)")
    parser.add_argument("--write", action="store_true", help="스냅숏 파일을 쓴다(안 주면 바뀌는 것만 보여 준다)")
    parser.add_argument("--locale", choices=tuple(FIXTURES), default="ko", help="스냅숏 로캘(기본 ko)")
    args = parser.parse_args(argv)
    if args.write:
        FIXTURES[args.locale].write_text(dump_fixture(build(locale=args.locale)), encoding="utf-8",
                                         newline="\n")
        print(f"wrote {FIXTURES[args.locale]}")
        return 0
    old = load_fixture(args.locale)
    new = build(old["composed_sheets"], args.locale)
    changed = [k for k in ("system",) if old[k] != new[k]]
    changed += [name for name in new["cases"] if dump(old["cases"].get(name)) != dump(new["cases"][name])]
    changed += [name for name in old["cases"] if name not in new["cases"]]
    print("changed:", changed or "none")
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
