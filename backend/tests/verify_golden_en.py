"""The English verifier corpus: a helper, not a test. `verify(..., locale="en")` results are frozen and checked byte for
byte by `tests/test_verify_golden.py`. No engine, DB or LLM.

Answers: `card` (every English card text from `tests/fixtures/card_golden_en` plus `MUTATIONS`) and `composed` (English
versions of the Korean answer classes, each naming its `check`; every issue kind has a flagged and a passing answer).
`python -m tests.verify_golden_en [--write]`."""
from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from pathlib import Path
from typing import Any

from tests import card_corpus as CC
from tests import verify_golden as VG

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "verify_golden_en.json"
KINDS = VG.KINDS
LOCALE = "en"

ROOK_D1 = VG.ROOK_D1
"""Composed position (not a real game): White Kb1 Rd1 Pa3, Black Kc8 Nd5 Pb7. White is 2 points up."""


def _judgement(label: str = "ok", label_text: str = "decent move", honesty: str = "", **extra: Any) -> dict:
    return {"label": label, "label_text": label_text, "drop": 0.1, "near_threshold": False, "honesty_text": honesty,
            "score_before": 0.3, "score_after": 0.2, **extra}


def composed_sheets() -> dict[str, dict]:
    """The composed sheets `COMPOSED` names. The judgement texts are the English pack's wording."""
    sheets = {
        "rook_d1": VG._composed(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"]),
        "rook_d1_black_viewer": VG._composed(ROOK_D1, viewer="black", best=("Rxd5", "d1d5")),
        "rook_d1_soft": VG._composed(ROOK_D1, best=("Rxd5", "d1d5"), judgement=_judgement(
            honesty="The eval difference is small (0.1 points). Do not argue for a reason strongly.")),
        "rook_d1_unjudged": VG._composed(ROOK_D1, best=("Rxd5", "d1d5"),
                                         judgement=_judgement(label="unjudged", label_text="not judged")),
        "rook_d1_blunder": VG._composed(ROOK_D1, best=("Rxd5", "d1d5"), judgement={
            "label": "blunder", "label_text": "blunder", "drop": 3.0, "near_threshold": False, "honesty_text": "",
            "score_before": 3.0, "score_after": 0.0, "played_san": "Rd2"}),
        "rook_d1_other_best": VG._composed(ROOK_D1, best=("Ra1", "d1a1")),
    }
    unknown = copy.deepcopy(sheets["rook_d1"])
    unknown["context"]["viewer_known"] = False
    sheets["rook_d1_unknown"] = unknown
    return sheets


COMPOSED: list[tuple[str, str, str]] = [
    # (sheet, the check this answer is about, answer). Sheets: `composed_sheets()`, `llm:<llm_sheets function>`.
    # illegal_move
    ("rook_d1", "illegal_move", "Play Rd8 next. You should play Rd7."),
    ("rook_d1", "illegal_move", "Play Rd1 to defend."),
    ("rook_d1", "illegal_move", "Play Rxd5 next. The rook takes the knight."),
    ("rook_d1", "illegal_move", "Ra1 retreats, then Ra8 comes in. O-O-O isn't possible."),
    ("rook_d1", "illegal_move", "Rd1 guards the pawn on a3. With Rd1 defending, you hold."),
    # unsupported_move (SAN, spoken moves, named captures)
    ("rook_d1", "unsupported_move", "Play a4. Rd3 is also possible."),
    ("rook_d1", "unsupported_move", "Move the rook to d2. The king goes to c2."),
    ("rook_d1", "unsupported_move", "Rxd5 wins the knight. The rook to a1 is not possible."),
    ("rook_d1", "unsupported_move", "Rd1 takes the knight on d5. Rd1 captures on d5."),
    ("rook_d1_other_best", "unsupported_move", "Rd1 takes the knight on d5."),
    ("rook_d1_other_best", "unsupported_move", "Rd1 takes the d5 knight. Rd1 captures."),
    ("rook_d1", "unsupported_move", "The b7 square, the d-file, square e5. From a4 to a5. The pawn on a3 guards b4."),
    ("rook_d1", "unsupported_move", "♖d1 is good. ♔b1 is safe. ♙a3 is there."),
    # piece_mismatch (square + piece, owner, piece names)
    ("rook_d1", "piece_mismatch", "The rook on d1, the knight on d5, the pawn on b7, the pawn on a3. There is a bishop on c4."),
    ("rook_d1", "piece_mismatch", "Your rook on d1 is active. Your opponent's knight on d5 is loose. Your a3 pawn is safe."),
    ("rook_d1", "piece_mismatch", "Your opponent's rook on d1 is strong. Your knight on d5 is weak."),
    ("rook_d1_black_viewer", "piece_mismatch",
     "Your opponent's rook on d1 is strong. My knight on d5 is weak. Your pawn on b7 is fine."),
    ("rook_d1_black_viewer", "piece_mismatch", "Your rook on d1 is strong."),
    ("rook_d1_unknown", "piece_mismatch", "Your rook on d1 is active. Your opponent's knight on d5 is loose."),
    ("rook_d1", "piece_mismatch", "Your least active piece is Rd1. Rd1 is guarding the pawn. The stuck piece is Rd8."),
    ("rook_d1", "piece_mismatch", "Rd8 is doing nothing. The trapped Qd2 is a problem."),
    ("rook_d1", "piece_mismatch", "After Rxd5 b5, the rook on b5 is strong."),
    # role_mismatch
    ("llm:italian", "role_mismatch",
     "Your opponent's best move is Nf6. Your opponent's threat is Nxe4. The threat is Bb5. The best move is Bc4."),
    ("llm:italian", "role_mismatch", "The best move is clearly Bb5. Bb5 is the best move. The top choice is Bb5."),
    ("llm:italian", "role_mismatch", "The best move was Bc4, not Bb5. Bc4 is the strongest move."),
    ("llm:italian", "role_mismatch", "You played Bb5. The move you played was d4."),
    ("llm:italian", "role_mismatch", "You played Bc4. Your move Bc4 develops. Your threat is Bb5."),
    ("llm:italian", "role_mismatch", "After Bb5 a6, the best move is Ba4. If you take, the best move is Bc4."),
    ("llm:italian", "role_mismatch",
     "Their best move is Nf6. Black's best move is Nf6. Nf6 is the best reply. For your opponent, Nf6 is best."),
    ("llm:italian", "role_mismatch", "The best move is the e5 square. With the best move, Nxe4 no longer works."),
    ("llm:tal_qc7_other_side", "role_mismatch", "Your opponent played Qc7. The best move is Nxd4."),
    ("llm:tal_qc7_other_side", "role_mismatch", "Your opponent played Nxd4. The best move is Qc7."),
    # tone
    ("rook_d1_soft", "tone", "This move is a terrible blunder."),
    ("rook_d1_soft", "tone", "This move is not a blunder. It isn't really a serious mistake. It's far from the worst move."),
    ("rook_d1_soft", "tone", "This move threw away the game."),
    ("rook_d1_soft", "tone", "It sits on the line between ‘mistake’ and ‘blunder’."),
    ("rook_d1_unjudged", "tone", "This move is a bad move."),
    ("rook_d1_unjudged", "tone", "Whether this is a good move or not isn't judged. We don't call it a mistake."),
    ("rook_d1_blunder", "tone", "The move you played is a fine move. This move is a minor slip."),
    ("rook_d1_blunder", "tone", "Rd2 is no problem."),
    ("rook_d1_blunder", "tone", "Rd2 looks like a good move, but it is a blunder. Rd2 is not a good move."),
    # number_mismatch
    ("llm:evergreen_qxf3", "number_mismatch", "Your winning chances drop by 61 percent. The win probability is 40%."),
    ("llm:evergreen_qxf3", "number_mismatch", "The difference is about 30%. A 20% drop. A 61% point swing."),
    ("llm:evergreen_qxf3", "number_mismatch", "The eval drops by 5.2. A 5.2-point drop. The loss is about 5.2."),
    ("llm:evergreen_qxf3", "number_mismatch", "The eval drops by 2.0."),
    ("llm:evergreen_qxf3", "number_mismatch", "The eval is −5.2. The eval is +0.1."),
    ("llm:evergreen_qxf3", "number_mismatch", "The eval is +3.3."),
    ("llm:evergreen_qxf3", "number_mismatch", "You lose 2 pawns. You lose 9 points. A 3-point loss."),
    ("llm:evergreen_qxf3", "number_mismatch", "I'm 100% sure about this. The move takes 3 seconds."),
    # unsupported_tactic
    ("llm:italian", "unsupported_tactic", "There is a fork, a pin and a skewer."),
    ("llm:italian", "unsupported_tactic", "There is a double attack. It's a discovered attack. A double check."),
    ("llm:italian", "unsupported_tactic", "An overloaded piece. Removing the defender works. The back rank is weak."),
    ("llm:italian", "unsupported_tactic", "A trapped bishop. Look at the x-ray. It's a desperado."),
    ("llm:italian", "unsupported_tactic", "There is no fork here. It isn't a pin. The fork doesn't work. No real skewer."),
    # unsupported_positional
    ("llm:italian", "unsupported_positional", "The backward pawn is weak."),
    ("llm:italian", "unsupported_positional", "There is an outpost. The rook on the 7th rank is strong."),
    ("llm:italian", "unsupported_positional", "There is a passed pawn. The pawn shield is weak."),
    ("llm:italian", "unsupported_positional", "Your king is exposed. The king's shelter is broken."),
    ("llm:italian", "unsupported_positional",
     "There are no weak pawns. It isn't an outpost. No isolated pawns at all. No passed pawns."),
    # material_mismatch
    ("rook_d1", "material_mismatch", "You are up 2 points. White is 2 points ahead. Black is 2 points behind."),
    ("rook_d1", "material_mismatch", "I'm up two pawns. You're ahead by 2 points of material. You are up about 2 pawns."),
    ("rook_d1", "material_mismatch", "Your opponent is up 2 points. Black is up 2 points."),
    ("rook_d1", "material_mismatch", "White is 3 points ahead."),
    ("rook_d1", "material_mismatch", "Material is equal. The material is even. Equal material."),
    ("rook_d1", "material_mismatch",
     "To stay ahead you need to be up 2 points. You gave up the knight, so you are 3 points behind."),
    ("rook_d1", "material_mismatch", "After Rxd5, you are up 5 points. With Rxd5 you will be 5 points ahead."),
    ("rook_d1", "material_mismatch", "You will be 3 points ahead. Material becomes equal."),
    ("rook_d1", "material_mismatch", "You have 2 more points of material. Right now you are up 2 points."),
    ("rook_d1", "material_mismatch", "Currently you are 3 points ahead."),
    ("rook_d1", "material_mismatch", "Push a pawn up the board. You are a pawn up? No. Are you up 3 points?"),
    ("rook_d1_black_viewer", "material_mismatch", "You are 2 points behind. Your opponent is up 2 points. Black is 2 points down."),
    ("rook_d1_black_viewer", "material_mismatch", "You are up 2 points."),
    ("rook_d1_unknown", "material_mismatch", "You are up 2 points. Your opponent is 2 points ahead."),
    # "a"/"an" is a count only in a net-material frame; a count without the word "material" is checked only when it
    # matches neither the material nor the eval, and never in an eval sentence.
    ("llm:italian", "material_mismatch", "Nxe5 picks up a pawn."),
    ("llm:italian", "material_mismatch", "This sets up a pawn break. This sets up a pawn chain on the light squares."),
    ("llm:italian", "material_mismatch", "The bishop is stuck behind a pawn. The king hides behind a pawn."),
    ("llm:italian", "material_mismatch", "Line up a pawn break with c5."),
    ("llm:italian", "material_mismatch", "White is up 2 points in the evaluation. The engine has White up 2 points."),
    ("llm:italian", "material_mismatch", "The eval goes down 2 points."),
    ("llm:italian", "material_mismatch", "Your opponent is up 2 pawns in the evaluation, though material is level."),
    ("llm:italian", "material_mismatch", "White is up 1 point."),
    ("llm:italian", "material_mismatch", "White is up 3 points."),
    ("llm:italian", "material_mismatch", "White is up 1 point of material."),
    ("rook_d1_black_viewer", "material_mismatch", "You're up a pawn."),
    ("rook_d1_soft", "tone", "Do a quick blunder check before every move."),
    # A piece-word capture is compared only with its own SAN; a count claim without "material" may be the eval (points)
    # or the pawn count (pawns); wings, eval sentences and same-clause negations are skipped.
    ("rook_d1", "piece_mismatch", "Rxd5 takes the pawn on b7. Rd1 takes the knight (Rxd5)."),
    ("rook_d1", "piece_mismatch", "Rd1 can take the knight on d5, but Rxd5 is better."),
    ("rook_d1", "material_mismatch", "White has an extra pawn on the queenside. White has an extra pawn."),
    ("rook_d1", "material_mismatch", "White is 2 points ahead in material. Right now Black is 2 points ahead."),
    ("rook_d1_soft", "material_mismatch", "White is 1 point ahead. In material, White is 1 point ahead."),
    ("rook_d1", "material_mismatch",
     "In the evaluation, White is 4 points ahead. Is White 4 points ahead? I wouldn't say White is 4 points ahead."),
    ("rook_d1", "material_mismatch", "It isn't over, but White is 4 points ahead."),
    # Piece-unit claims (that piece's count or that much material), pawn counts answered in pawns, and "blunder check"
    # advice. The previous move's owner needs a board with a move stack, so it is in `test_llm_verify_en`.
    ("rook_d1", "material_mismatch", "White is up the exchange. Black has an extra knight. You have one more rook."),
    ("rook_d1", "material_mismatch", "You're a knight up. White is down the exchange. You are up a queen."),
    ("rook_d1", "material_mismatch", "Your opponent is a piece up. White is a piece up."),
    ("rook_d1_black_viewer", "material_mismatch", "You are down the exchange. You have one fewer knight."),
    ("rook_d1", "material_mismatch",
     "In the evaluation, White is up a queen. Is White up a queen? White has an extra knight on the kingside."),
    ("rook_d1", "material_mismatch", "White has one more pawn."),
    ("rook_d1_soft", "tone", "Blunder-checking every move helps. Check every move for blunders. Make blunder checks a habit."),
    ("rook_d1_soft", "tone", "Do a blunder check. This move is a blunder."),
    # Developed / attacking pieces are no material claim; a confirmed blunder is a verdict.
    ("rook_d1", "material_mismatch",
     "White has three more pieces developed. White has an extra piece in the attack. You have two more pieces aimed at f7."),
    ("rook_d1", "material_mismatch", "It feels like Black is a bishop down. You're down a knight's worth of time."),
    ("rook_d1_soft", "tone", "A blunder was confirmed."),
    ("rook_d1_soft", "tone", "Avoid blunders by checking every move."),
    # A context word counts only in the claim's own clause.
    ("rook_d1", "material_mismatch", "White is a queen up, so attack. The bishop is passive, but Black is a rook up."),
]
"""English versions of the Korean answer classes: piece names and move words, square + piece and ownership, roles,
tone, numbers, tactic and positional names, material claims, spoken moves and square words, figurines, named captures."""

_POINTS_RE = re.compile(r"(?<![\d.])(\d+) point")
_PIECE_NAME_RE = VG._PIECE_NAME_RE


def _bump_points(text: str) -> str | None:
    match = _POINTS_RE.search(text)
    return None if not match else text[:match.start(1)] + str(int(match.group(1)) + 1) + text[match.end(1):]


def _swap_side(text: str) -> str | None:
    for old, new in (("your opponent's ", "your "), ("Your opponent's ", "Your "), ("your ", "your opponent's "),
                     ("Your ", "Your opponent's ")):
        if old in text:
            return text.replace(old, new, 1)
    return None


MUTATIONS = (("points+1", _bump_points), ("side_swap", _swap_side), ("piece_file+1", VG._shift_piece))
"""Small wrong edits of a card text: add 1 to the first "N point", swap the first side word (your / your opponent's),
move the first piece name one file."""


def card_text(fixture: dict) -> str:
    return VG.card_text(fixture)


def case_text(case: dict) -> str:
    if case.get("card_text") is None:
        return case["text"]
    text = card_text(CC.load_fixture(case["sheet"][len("card_en:"):], LOCALE))
    return text if case["card_text"] == "as_is" else dict(MUTATIONS)[case["card_text"]](text)


def resolve(ref: str, sheets: dict[str, dict]) -> dict:
    if ref.startswith("card_en:"):
        return CC.load_fixture(ref[len("card_en:"):], LOCALE)["sheet"]
    return VG.resolve(ref, sheets)


def rows() -> tuple[dict[str, dict], list[dict]]:
    """(frozen sheets, case inputs)."""
    sheets: dict[str, dict] = {}
    out: list[dict] = []
    for name in CC.fixture_names(LOCALE):
        text = card_text(CC.load_fixture(name, LOCALE))
        out.append({"source": "card", "sheet": f"card_en:{name}", "card_text": "as_is"})
        for label, mutate in MUTATIONS:
            changed = mutate(text)
            if changed and changed != text:
                out.append({"source": "card", "sheet": f"card_en:{name}", "card_text": label})
    named = composed_sheets()
    for name, check, text in COMPOSED:
        if name.startswith("llm:"):
            ref = name
        else:
            sheet = VG._plain(named[name])
            ref = VG._sheet_id(sheet)
            sheets.setdefault(ref, sheet)
        out.append({"source": "composed", "sheet": ref, "check": check, "text": text})
    return sheets, out


def run_case(case: dict, sheets: dict[str, dict]) -> dict:
    from chess_tutor.llm.verify import verify
    sheet = copy.deepcopy(resolve(case["sheet"], sheets))
    return verify(case_text(case), sheet, locale=LOCALE)


def build(sheets: dict[str, dict], cases: list[dict]) -> dict:
    done = []
    for case in cases:
        entry = {k: case[k] for k in ("source", "sheet", "check", "text", "card_text") if k in case}
        entry["out"] = run_case(case, sheets)
        done.append(entry)
    return {"sheets": sheets, "cases": done}


def dump(obj: Any) -> str:
    return VG.dump(obj)


def dump_fixture(fixture: dict) -> str:
    return VG.dump_fixture(fixture)


def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="English verifier snapshot (write only on purpose)")
    parser.add_argument("--write", action="store_true", help="write the snapshot")
    args = parser.parse_args(argv)
    sheets, cases = rows()
    new = build(sheets, cases)
    if args.write:
        FIXTURE.write_text(dump_fixture(new), encoding="utf-8", newline="\n")
        kinds = {i["kind"] for c in new["cases"] for i in c["out"]["issues"]}
        print(f"wrote {FIXTURE}: {len(cases)} cases, {len(sheets)} sheets, kinds missing: {set(KINDS) - kinds}")
        return 0
    old = load_fixture()
    changed = [i for i, (a, b) in enumerate(zip(old["cases"], new["cases"])) if dump(a) != dump(b)]
    changed += list(range(len(old["cases"]), len(new["cases"])))
    for i in changed[:40]:
        print(i, case_text(new["cases"][i])[:80].replace("\n", " "))
    print("changed:", len(changed), "cases:", len(new["cases"]))
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
