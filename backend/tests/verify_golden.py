"""Snapshot corpus of verifier results, checked byte for byte by `tests/test_verify_golden.py`. A helper, not a test.

Answers come from `harvest` (calls the verifier tests make; `private/` bench answers are skipped), `card` (card golden
text plus `MUTATIONS`) and `composed` (`COMPOSED`; every issue kind in `KINDS`). Sheets are referenced by name
(`card:<name>`, `llm:<function>`) or frozen by content hash. CLI: `--write`, `--harvest`, `--extend`, `--coverage`."""
from __future__ import annotations

import argparse
import copy
import hashlib
import io
import json
import os
import re
import sys
import unittest
from pathlib import Path
from typing import Any, Iterable

from tests import card_corpus as CC

FIXTURE = Path(__file__).resolve().parent / "fixtures" / "verify_golden.json"

KINDS = ("illegal_move", "unsupported_move", "piece_mismatch", "tone", "role_mismatch", "number_mismatch",
         "unsupported_tactic", "unsupported_positional", "material_mismatch")
"""Every issue kind the verifier emits (items 1–9 of the `llm/verify.py` module docstring)."""

HARVEST_MODULES = ("tests.test_llm_verify", "tests.test_facts_tactics", "tests.test_facts_positional")

LLM_SHEETS = ("evergreen_qxf3", "blitz_qe5", "tal_rf7", "tal_qc7_other_side", "italian")
"""Sheet functions of `tests/llm_sheets.py`; equal sheets are referenced by name (`llm:<function>`), not frozen again."""


# Fact sheets

def dump(obj: Any) -> str:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":"))


def _sheet_id(sheet: dict) -> str:
    return "sha:" + hashlib.sha256(dump(sheet).encode("utf-8")).hexdigest()[:12]


def _plain(obj: Any) -> Any:
    """The shape after one JSON round trip (the check also uses the sheet as read from the file)."""
    return json.loads(dump(obj))


def card_sheet(name: str) -> dict:
    return CC.load_fixture(name)["sheet"]


def card_text(fixture: dict) -> str:
    """All text the card shows: fact panel lines and the template answer (same shape as
    `dev/invariants/corpus.card_text`)."""
    lines = [line.get("text") or "" for line in fixture["out"]["fact_lines"]]
    return "\n".join([*lines, fixture["out"]["answer"] or ""])


def resolve(ref: str, sheets: dict[str, dict]) -> dict:
    if ref.startswith("card:"):
        return card_sheet(ref[len("card:"):])
    if ref.startswith("llm:"):
        from tests import llm_sheets
        return _plain(getattr(llm_sheets, ref[len("llm:"):])())
    stored = sheets[ref]
    if "_base" in stored:                          # an edited `llm_sheets` sheet: only the edited fields are frozen
        sheet = resolve(stored["_base"], sheets)
        sheet.update({k: v for k, v in stored.items() if k != "_base"})
        return sheet
    return stored


def _derived(sheet: dict) -> dict | None:
    """For an edited `llm_sheets` sheet (`with_judgement` etc.): `{_base: "llm:<function>", changed fields…}`. The
    position is not written again."""
    fen = (sheet.get("context") or {}).get("fen")
    for name in LLM_SHEETS:
        base = resolve(f"llm:{name}", {})
        if fen and base["context"].get("fen") == fen and list(base) == list(sheet) \
                and dump(base["context"]) == dump(sheet["context"]):
            return {"_base": f"llm:{name}", **{k: v for k, v in sheet.items() if dump(v) != dump(base[k])}}
    return None


# Collecting answers

def harvest() -> list[tuple[dict, str, str | None]]:
    """Runs the verifier tests quietly and collects the `verify(text, sheet, board=…)` calls → (sheet, answer, board
    FEN)."""
    import importlib

    from chess_tutor.llm import verify as V

    calls: list[tuple[dict, str, str | None]] = []
    real = V.verify

    def spy(text, factsheet, *args, **kwargs):
        board = kwargs.get("board")
        calls.append((_plain(copy.deepcopy(factsheet or {})), text, board.fen() if board is not None else None))
        return real(text, factsheet, *args, **kwargs)

    V.verify = spy
    os.environ["CHESS_TUTOR_GOLDEN_HARVEST"] = "1"      # local bench answers (private/) stay out of tracked files
    try:
        suite = unittest.TestSuite()
        for name in HARVEST_MODULES:
            sys.modules.pop(name, None)                    # re-import so `from … import verify` gets the spy
            suite.addTests(unittest.defaultTestLoader.loadTestsFromModule(importlib.import_module(name)))
        result = unittest.TextTestRunner(stream=io.StringIO(), verbosity=0).run(suite)
        if not result.wasSuccessful():
            raise SystemExit(f"검증기 테스트가 실패해 말뭉치를 모으지 않는다: {result.failures + result.errors}")
    finally:
        V.verify = real
        os.environ.pop("CHESS_TUTOR_GOLDEN_HARVEST", None)
        for name in HARVEST_MODULES:
            sys.modules.pop(name, None)
    return calls


_POINTS_RE = re.compile(r"(?<![\d.])(\d+)점")
_PIECE_NAME_RE = re.compile(r"(?<![A-Za-z0-9])([KQRBN])([a-h])([1-8])(?![A-Za-z0-9])")


def _bump_points(text: str) -> str | None:
    match = _POINTS_RE.search(text)
    return None if not match else text[:match.start(1)] + str(int(match.group(1)) + 1) + text[match.end(1):]


def _swap_side(text: str) -> str | None:
    for old, new in (("내가 ", "상대가 "), ("상대가 ", "내가 "), ("내 ", "상대 "), ("상대 ", "내 ")):
        if old in text:
            return text.replace(old, new, 1)
    return None


def _shift_piece(text: str) -> str | None:
    match = _PIECE_NAME_RE.search(text)
    if not match:
        return None
    file = "abcdefgh"[("abcdefgh".index(match.group(2)) + 1) % 8]
    return text[:match.start(2)] + file + text[match.end(2):]


MUTATIONS = (("points+1", _bump_points), ("side_swap", _swap_side), ("piece_file+1", _shift_piece))
"""Slightly wrong card texts: +1 on the first "N points", the first side word swapped, the first piece name's file shifted
by one. This freezes warning texts that correct text never produces."""


def card_rows() -> list[tuple[str, str]]:
    """(card golden case, mutation). The text is not frozen — it is built on demand from the card golden's frozen
    output (`case_text`)."""
    rows: list[tuple[str, str]] = []
    for name in CC.fixture_names():
        text = card_text(CC.load_fixture(name))
        rows.append((name, "as_is"))
        for label, mutate in MUTATIONS:
            changed = mutate(text)
            if changed and changed != text:
                rows.append((name, label))
    return rows


def case_text(case: dict) -> str:
    """The case's answer. For a card case: the card golden text (`card_text`) with a `MUTATIONS` mutation applied."""
    if case.get("card_text") is None:
        return case["text"]
    text = card_text(CC.load_fixture(case["sheet"][len("card:"):]))
    if case["card_text"] == "as_is":
        return text
    return dict(MUTATIONS)[case["card_text"]](text)


# Hand-built position (not a real game). Few pieces, so it shares fewer than 8 piece-on-square matches with any
# personal game.
ROOK_D1 = "2k5/1p6/8/3n4/8/P7/8/1K1R4 w - - 0 1"           # White Kb1 Rd1 Pa3, Black Kc8 Nd5 Pb7 — White +2


def _composed(fen: str, *, viewer: str = "white", best: tuple[str, str] | None = None,
              pv_uci: list[str] | None = None, judgement: dict | None = None) -> dict:
    import chess
    lines = []
    if best:
        lines.append({"rank": 1, "san": best[0], "uci": best[1], "cp": 0, "mate": None, "score": 0.0,
                      "pv_san": [best[0]], "pv_uci": pv_uci or []})
    mover = "white" if chess.Board(fen).turn else "black"
    engine: dict = {"multipv": lines}
    if judgement:
        engine["judgement"] = judgement
    return {"context": {"fen": fen, "viewer_color": viewer, "mover_is_viewer": viewer == mover, "side_to_move": mover},
            "engine": engine, "threats": {}}


def _soft(label: str = "ok", label_text: str = "괜찮은 수", honesty: str = "", **extra: Any) -> dict:
    return {"label": label, "label_text": label_text, "drop": 0.1, "near_threshold": False, "honesty_text": honesty,
            "score_before": 0.3, "score_after": 0.2, **extra}


def composed_sheets() -> dict[str, dict]:
    """Hand-built sheets that `COMPOSED` refers to by name."""
    return {
        "rook_d1": _composed(ROOK_D1, best=("Rxd5", "d1d5"), pv_uci=["d1d5", "b7b5", "d5b5"]),
        "rook_d1_black_viewer": _composed(ROOK_D1, viewer="black", best=("Rxd5", "d1d5")),
        "rook_d1_soft": _composed(ROOK_D1, best=("Rxd5", "d1d5"),
                                  judgement=_soft(honesty="차이가 작다. 단정하지 말 것.")),
        "rook_d1_unjudged": _composed(ROOK_D1, best=("Rxd5", "d1d5"),
                                      judgement=_soft(label="unjudged", label_text="판정 안 함")),
        "rook_d1_blunder": _composed(ROOK_D1, best=("Rxd5", "d1d5"), judgement={
            "label": "blunder", "label_text": "큰 실수", "drop": 3.0, "near_threshold": False, "honesty_text": "",
            "score_before": 3.0, "score_after": 0.0, "played_san": "Rd2"}),
    }


COMPOSED: list[tuple[str, str]] = [
    # (sheet, answer). The sheet is a `composed_sheets()` name, `llm:<llm_sheets function>` or
    # `card:<card golden case>`.
    # piece names and move words
    ("rook_d1", "가장 답답한 건 Rd1이에요. Rd1이 지키고 있어요. 나쁜 기물은 Rd8이에요."),
    ("rook_d1", "Rd8은 놀고 있어요. 갇힌 Qd2가 있어요. 묶인 Bc4도 있어요."),
    ("rook_d1", "Rd8로 가면 좋아요. Rd7을 둬야 해요. Rd6으로 이동하면 돼요. Rd3을 두세요."),
    ("rook_d1", "Rd1은 두 칸 위의 a3 폰을 지켜요. Rd1은 둘 다 지켜요."),
    ("rook_d1", "Ra1로 물러나 Ra8까지 침투해요. Nc3로 들어가면 돼요."),
    ("rook_d1", "Rxd5 b5 뒤 Rb5 룩이 서요. 수순 끝의 Rb6은 답답해요."),
    # square + piece, ownership
    ("rook_d1", "d1의 룩, d5에 있는 나이트, b7 위의 폰, a3에 선 폰. c4 비숍은 없어요."),
    ("rook_d1", "상대방의 d1 룩이 강해요. 내 d5 나이트가 약해요. 당신의 룩(d1)이 좋아요."),
    ("rook_d1_black_viewer", "상대편의 d1 룩이 강해요. 제 d5 나이트가 약해요. 나의 폰(b7)이 좋아요."),
    # roles
    ("llm:italian", "상대방의 최선은 Nf6이다. 상대편의 위협은 Nxe4다. 노림수는 Bb5다. 가장 좋은 수는 Bc4다."),
    ("llm:italian", "제일 좋은 수는 바로 Bb5다. 최선수 역시 Bb5이다. Bb5가 단연 최선이에요. 최선은 Bc4지만 아니다."),
    ("llm:italian", "당신이 둔 수는 Bb5다. 네가 둔 Bb5가 좋다. 실제로 둔 수 d4는 별로다. 놔둔 f7 폰이 약하다."),
    ("llm:italian", "그냥 둔 f7 폰이 약하다. 내 위협은 Bb5다. 나의 노림수는 Bb5다."),
    ("llm:italian", "Bc4가 최선이었다. Bc4가 최선이며 좋다. Bc4가 최선이고 Bb5는 아니다. 최선은 e5 칸을 지키는 수다."),
    ("llm:italian", "Bb5 a6 다음 최선은 Ba4다. Bb5 a6 이후 최선은 Bc4다. 그러면 최선은 Bc4다. 받으면 최선은 Bc4다."),
    # tone
    ("rook_d1_soft", "Rd2는 치명적이에요. 결정적 실수예요. 패착이에요."),
    ("rook_d1_soft", "Rd2는 블런더는 아니에요. 심각한 수준은 아니에요. 최악이라고 하기는 어려워요. 망했다고 할 수 없어요."),
    ("rook_d1_soft", "Rd2로 던졌어요."),
    ("rook_d1_unjudged", "Rd2는 나쁜 수예요."),
    ("rook_d1_unjudged", "Rd2가 좋은 수인지는 판정하지 않아요. 최선이 아니라고 단정하지 않아요."),
    ("rook_d1_blunder", "둔 수는 무난한 수예요. 이 수는 사소한 실수예요."),
    ("rook_d1_blunder", "Rd2는 문제 없어요. Rd2는 취향 차이예요. Rd2는 별 차이 없어요. Rd2는 작은 차이예요."),
    ("rook_d1_blunder", "Rd2는 괜찮은 수인 줄 알았지만 실수예요. Rd2는 무난한 수 같지만 아니에요."),
    # numbers
    ("llm:evergreen_qxf3", "승률이 61퍼센트 떨어진다. 이길 확률은 40%다. 차이는 약 30%다. 승리 확률 20% 정도."),
    ("llm:evergreen_qxf3", "평가가 5.2만큼 떨어졌다. 5점 가량 손해다. 손실은 약 5.2. 점수 차이 5.7. 평가 차이는 9.9."),
    ("llm:evergreen_qxf3", "평가는 −5.2다. 평가는 +0.1이다. 평가는 −2.5다. 평가 −1.0에서 시작한다."),
    ("llm:evergreen_qxf3", "2개 손해예요. 9폰을 잃어요. 3점을 내려요. 5점 하락."),
    # tactic names
    ("llm:italian", "양득을 노려요. 더블 어택이 있어요. 스큐워가 보여요. 디스커버리 공격이에요. 발견 체크예요."),
    ("llm:italian", "더블 체크예요. 과부하된 기물이에요. 수비 기물 제거가 답이에요. 백 랭크가 약해요. 갇힌 비숍이에요."),
    ("llm:italian", "엑스레이로 봐요. 데스페라도예요. a fork and a pin, a skewer, a discovered attack, x-ray."),
    ("llm:italian", "포크 같은 전술은 없어요. 핀은 아니에요. 핀트가 맞아요. 스큐어 류의 공격은 없어요."),
    # weaknesses and strong squares
    ("llm:italian", "뒤처진 d6 폰이 약해요. 아웃 포스트가 있어요. 7랭크 룩이 좋아요. 패스트 폰이 있어요."),
    ("llm:italian", "킹 방패 폰이 약해요. 킹 앞이 허술해요. 킹 옆에 구멍이 있어요. 킹 주변이 뚫렸어요."),
    ("llm:italian", "약한 폰은 하나도 없어요. 요충지는 전혀 아니에요. 고립된 폰이 크게 없어요. 통과 폰은 없어요."),
    ("llm:italian", "isolated pawns, weak pawn, outposts, 7th rank, passed pawn, the pawn shield is weak."),
    # material
    ("rook_d1", "물량은 나는 2점 앞서요. 물량: 백이 2점 많습니다. 흑 쪽이 2점 적다. 물량상으로는 제가 2점 앞섭니다."),
    ("rook_d1", "물량에서 저는 2점 앞서요. 물량으로는 상대방이 2점 뒤진 상태예요. 물량상 대략 2점 유리해요."),
    ("rook_d1", "물량은 상대가 2점 많다. 물량은 흑이 2점 적습니다. 물량은 백이 2점 차이로 앞서요."),
    ("rook_d1", "물량은 서로 같아요. 물량은 완전히 대등해요. 물량도 동등해요."),
    ("rook_d1", "물량을 되찾으려면 물량은 같아요. 나이트를 희생해 물량이 2점 손해예요. 비숍을 버리고 물량은 3점 뒤져요."),
    ("rook_d1", "Rxd5까지 가면 물량은 내가 5점 앞서요. Rxd5로는 물량은 내가 4점 앞서요."),
    ("rook_d1", "물량은 내가 2점 앞서게 돼요. 물량은 같게 돼요. 물량이 같아지고 끝나요."),
    ("rook_d1", "내가 2점이나 더 적은 물량을 가졌어요. 물량이 이미 2점 앞서요. 물량이 여전히 2점 앞서요."),
    ("rook_d1_black_viewer", "물량은 내가 2점 뒤져요. 상대는 물량이 2점 유리해요. 흑은 백보다 물량이 2점 불리해요."),
    # moves in words, square names
    ("rook_d1", "룩을 d2로 옮겨요. 킹을 c2로 보내요. 룩을 a1으로 보내요."),
    ("rook_d1", "a4를 두면 좋아요. a4로 밀면 돼요. a4을 찔러요. b7 칸, d 파일, 5 랭크, a3 줄."),
    ("rook_d1", "a4에서 a5까지 가요. a3부터 a4쪽으로 가요. 0-0-0은 못 해요. O-O-O은 못 해요."),
    # figurines
    ("rook_d1", "♖d1이 좋아요. ♜d8은 없어요. ♔b1은 안전해요. ♙a3이 있어요."),
]
"""Wordings that `harvest` and `card` never reach: other forms of the side words (variants of "opponent", "I",
"you"), other endings of role wordings, other words and English names for tone, numbers, tactics and weaknesses,
particles, fillers, hypotheticals and change forms in material claims, moves in words and square words, figurines."""


def rows(*, harvested: list[tuple[dict, str, str | None]] | None = None) -> tuple[dict[str, dict], list[dict]]:
    """(sheets to freeze, case inputs). A case input is `{source, sheet, text, board}`."""
    sheets: dict[str, dict] = {}
    out: list[dict] = []
    seen: set[tuple[str, str, str | None]] = set()

    def add(source: str, ref: str, text: str | None, board: str | None = None, card: str | None = None) -> None:
        key = (ref, text if card is None else f"card_text:{card}", board)
        if key in seen:
            return
        seen.add(key)
        entry: dict = {"source": source, "sheet": ref}
        entry.update({"text": text, "board": board} if card is None else {"card_text": card})
        out.append(entry)

    builders = {dump(resolve(f"llm:{name}", {})): f"llm:{name}" for name in LLM_SHEETS}
    for sheet, text, board in harvested if harvested is not None else harvest():
        ref = builders.get(dump(sheet)) or _sheet_id(sheet)
        if not ref.startswith("llm:"):
            sheets.setdefault(ref, _derived(sheet) or sheet)
        add("harvest", ref, text, board)
    for name, label in card_rows():
        add("card", f"card:{name}", None, card=label)
    named = composed_sheets()
    for name, text in COMPOSED:
        if name.startswith(("card:", "llm:")):
            add("composed", name, text)
            continue
        sheet = _plain(named[name])                                       # hand-built sheets are frozen
        ref = _sheet_id(sheet)
        sheets.setdefault(ref, sheet)
        add("composed", ref, text)
    return sheets, out


# Results

def run_case(case: dict, sheets: dict[str, dict]) -> dict:
    import chess

    from chess_tutor.llm.verify import verify
    sheet = copy.deepcopy(resolve(case["sheet"], sheets))
    board = chess.Board(case["board"]) if case.get("board") else None
    return verify(case_text(case), sheet, board=board)


def build(sheets: dict[str, dict], cases: Iterable[dict]) -> dict:
    done = []
    for case in cases:
        entry = {k: case[k] for k in ("source", "sheet", "text", "board", "card_text") if k in case}
        entry["out"] = run_case(case, sheets)
        done.append(entry)
    return {"sheets": sheets, "cases": done}


def dump_fixture(fixture: dict) -> str:
    """File layout: one line per sheet and per case, so a case whose result changed is a one-line diff."""
    sheets = ",\n".join(f"  {dump(k)}: {dump(v)}" for k, v in sorted(fixture["sheets"].items()))
    cases = ",\n".join(f"  {dump(c)}" for c in fixture["cases"])
    return '{\n "sheets": {\n' + sheets + '\n },\n "cases": [\n' + cases + "\n ]\n}\n"


def load_fixture() -> dict:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))


def coverage_report(fixture: dict) -> int:
    """Runs the corpus and prints the lines of `verify.py` (and the pack's verifier lexicon, if any) never reached."""
    import trace

    from chess_tutor.llm import verify as V
    tracer = trace.Trace(count=True, trace=False)
    tracer.runfunc(lambda: [run_case(c, fixture["sheets"]) for c in fixture["cases"]])
    counts = tracer.results().counts
    path = V.__file__
    hit = {line for (file, line), n in counts.items() if file == path and n}
    import ast
    tree = ast.parse(Path(path).read_text(encoding="utf-8"))
    body_lines = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            for sub in node.body:
                if isinstance(sub, ast.Expr) and isinstance(sub.value, ast.Constant):
                    continue
                for inner in ast.walk(sub):
                    if isinstance(inner, ast.stmt):
                        body_lines.add(inner.lineno)
    missing = sorted(body_lines - hit)
    source = Path(path).read_text(encoding="utf-8").splitlines()
    for line in missing:
        print(f"{line:5d}: {source[line - 1].strip()}")
    print(f"{len(missing)} of {len(body_lines)} statement lines in functions not reached")
    return 0


def extend(old: dict) -> int:
    """Appends only the (answer, sheet, board) triples the verifier tests newly call, as `harvest` cases. Existing
    cases and their results stay byte for byte, so a verifier change adds its new tables without rewriting old results."""
    fresh_sheets, fresh = rows()
    known = {(dump(resolve(c["sheet"], old["sheets"])), case_text(c), c.get("board")) for c in old["cases"]}
    sheets = dict(old["sheets"])
    added = []
    for case in fresh:
        if case["source"] != "harvest":
            continue
        key = (dump(resolve(case["sheet"], fresh_sheets)), case["text"], case["board"])
        if key in known:
            continue
        known.add(key)
        if case["sheet"] in fresh_sheets:
            sheets.setdefault(case["sheet"], fresh_sheets[case["sheet"]])
        added.append(case)
    fixture = {"sheets": sheets, "cases": old["cases"] + build(sheets, added)["cases"]}
    FIXTURE.write_text(dump_fixture(fixture), encoding="utf-8", newline="\n")
    print(f"wrote {FIXTURE}: {len(added)} cases added, {len(fixture['cases'])} in all")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="검증기 결과 스냅숏 다시 만들기(일부러 바꿀 때만)")
    parser.add_argument("--write", action="store_true", help="입력은 두고 결과만 다시 쓴다")
    parser.add_argument("--harvest", action="store_true", help="입력까지 다시 모아 쓴다")
    parser.add_argument("--extend", action="store_true", help="새 검증기 테스트의 호출만 뒤에 덧붙인다(있는 사례는 그대로)")
    parser.add_argument("--coverage", action="store_true", help="말뭉치가 안 지나는 검증기 줄")
    args = parser.parse_args(argv)
    if args.harvest:
        sheets, cases = rows()
        fixture = build(sheets, cases)
        FIXTURE.write_text(dump_fixture(fixture), encoding="utf-8", newline="\n")
        kinds = {i["kind"] for c in fixture["cases"] for i in c["out"]["issues"]}
        print(f"wrote {FIXTURE}: {len(cases)} cases, {len(sheets)} sheets, kinds missing: {set(KINDS) - kinds}")
        return 0
    old = load_fixture()
    if args.coverage:
        return coverage_report(old)
    if args.extend:
        return extend(old)
    new = build(old["sheets"], old["cases"])
    changed = [i for i, (a, b) in enumerate(zip(old["cases"], new["cases"])) if dump(a) != dump(b)]
    if args.write:
        FIXTURE.write_text(dump_fixture(new), encoding="utf-8", newline="\n")
        print(f"wrote {FIXTURE}: {len(changed)} changed cases {changed}")
        return 0
    for i in changed:
        print(i, case_text(old["cases"][i])[:80].replace("\n", " "))
        print("   old:", dump(old["cases"][i]["out"])[:300])
        print("   new:", dump(new["cases"][i]["out"])[:300])
    print("changed:", len(changed))
    return 1 if changed else 0


if __name__ == "__main__":
    sys.exit(main())
