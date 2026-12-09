"""Fact sheets built cache-only and the Korean card text rendered from them. The text is parsed back and checked
against the board and the sheet (reusing the detectors in `llm/verify.py`), never by re-running the card planner."""
from __future__ import annotations

import re

import chess

from ...analysis.severity import format_score
from . import Result, invariant
from .corpus import Corpus, card_text

SCORE_RE = re.compile(r"(내 평가|백 기준 평가)\s*([+−-]?(?:M\d+|#|\d+\.\d))")
LEAD_RE = re.compile(r"(내가|상대가|백이|흑이)[^.()]{0,12}앞(?:서|선)")
SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+|\n")
"""Sentence ends: a full stop followed by a space, or a line end (the point in `5.2` is not one)."""
WORSE_BY = 0.5
"""A recommendation is worse than the played move when its eval is at least this much lower (the inaccuracy threshold;
smaller gaps are search noise)."""


def _sheets(corpus: Corpus, res: Result):
    """(game, ply, sheet) for every built sheet; a sheet the cache cannot build is skipped and counted."""
    by_id = {g.id: g for g in corpus.games}
    for (game_id, ply), (status, sheet) in corpus.sheets().items():
        res.count(f"sheet:{status}")
        if sheet is None:
            res.skip("sheet not cached")
            continue
        yield by_id[game_id], ply, sheet


def _viewer_sign(sheet: dict) -> tuple[int, bool]:
    """(+1/-1 to turn a mover-POV score into the card's score name, whether that name is "my eval")."""
    context = sheet.get("context") or {}
    mover_white = context.get("side_to_move") == "white"
    if context.get("viewer_known"):
        return (1 if context.get("mover_is_viewer") else -1), True
    return (1 if mover_white else -1), False          # "eval from White's side" = white's view


def _public(game, ply: int, sheet: dict, **extra) -> dict:
    j = ((sheet.get("engine") or {}).get("judgement") or {})
    out = {"ply": ply, "side": game.side(ply), "before": j.get("score_before"), "after": j.get("score_after"),
           "label": j.get("label")}
    out.update(extra)
    return out


@invariant("S4", "wording_matches_side",
           "\"내 평가 X\" on a card is the viewer's number (never the opponent's), \"내가/상대가 앞서\" agrees with its sign, "
           "and \"내/상대 <piece>\" names the right owner on the board.",
           blocking=True, group="sign")
def wording_matches_side(corpus: Corpus) -> Result:
    from ...llm.verify import _owner_issues, _reference_boards, board_of

    res = Result()
    for game, ply, sheet in _sheets(corpus, res):
        text = card_text(sheet)
        sign, mine_name = _viewer_sign(sheet)
        j = ((sheet.get("engine") or {}).get("judgement") or {})
        values = [(j.get("score_before"), j.get("mate_before")), (j.get("score_after"), j.get("mate_after"))]
        values += [(line.get("score"), line.get("mate")) for line in (sheet.get("engine") or {}).get("multipv") or []]
        right = {format_score(sign * v, None if m is None else sign * m) for v, m in values if v is not None}
        wrong = {format_score(-sign * v, None if m is None else -sign * m) for v, m in values if v is not None}
        problems = []
        for sentence in SENTENCE_SPLIT_RE.split(text):
            for match in SCORE_RE.finditer(sentence):
                said = match.group(2).replace("-", "−")
                if said not in right and said in wrong:
                    problems.append("score sign")
                elif said not in right:
                    res.count("score not in sheet (left to C2)")
                lead = LEAD_RE.search(sentence)
                if lead and said not in ("0.0",):
                    positive = not said.startswith("−")
                    viewer_side = lead.group(1) in ("내가",) if mine_name else lead.group(1) == "백이"
                    if viewer_side != positive:
                        problems.append("leader vs sign")
        boards = _reference_boards(sheet, board_of(sheet))
        if boards and _owner_issues(text, sheet, boards):
            problems.append("piece owner")
        for p in problems:
            res.count(p)
        res.check(not problems, game.id, "; ".join(problems), **_public(game, ply, sheet))
    return res


def _line_score(sheet: dict, uci: str) -> float | None:
    for line in (sheet.get("engine") or {}).get("multipv") or []:
        if line.get("uci") == uci and line.get("score") is not None:
            return float(line["score"])
    return None


SAME_SEARCH_EPS = 0.05
"""Within one search a best line is never below the played line; allow only centipawn rounding. Same value as
`analysis.recommend.SAME_SEARCH_EPS` (`tests/test_recommend.py` keeps them equal)."""
AFTER_SEARCH_TOLERANCE = 1.0
"""A played move outside the MultiPV is scored by a different search (the position after it), which differs by more
than noise, so only a gap this large counts."""


def _played_reference(sheet: dict) -> tuple[float, str] | None:
    """(the played move's score to compare offers against, its source): `result` (the move ended the game or allowed a
    claimed draw), `same_search` (a completed-depth line in the MultiPV before), else `after_search` (`score_after`),
    also for stale lines: a node-limited search leaves lower lines at a shallower depth, so they prove nothing."""
    engine = sheet.get("engine") or {}
    j = engine.get("judgement") or {}
    played = engine.get("played") or {}
    if j.get("score_after") is None:
        return None
    if j.get("draw") or j.get("allowed_draw") or j.get("mate_after") == 0 or _ended_on_board(sheet):
        return float(j["score_after"]), "result"
    same = _line_score(sheet, played.get("uci") or "")
    if same is not None and not _stale_line(sheet, played.get("uci") or ""):
        return same, "same_search"
    return float(j["score_after"]), "after_search"


def _stale_line(sheet: dict, uci: str) -> bool:
    """Whether the line of `uci` is stale (independent of `analysis.recommend.stale_flags`): shallower than MultiPV 1
    and not clearly below it; without depths, more than `SAME_SEARCH_EPS` above MultiPV 1. Values are the mover's view,
    unclamped; a mate ranks above any cp."""
    lines = (sheet.get("engine") or {}).get("multipv") or []
    if not lines or lines[0].get("uci") == uci:
        return False
    line = next((x for x in lines[1:] if x.get("uci") == uci), None)
    if line is None:
        return False
    first_value, value = _raw_value(lines[0]), _raw_value(line)
    if first_value is None or value is None:
        return False
    gap = round(value - first_value, 2)
    first_depth, depth = lines[0].get("depth"), line.get("depth")
    if isinstance(first_depth, int) and isinstance(depth, int):
        return depth < first_depth and gap >= -SAME_SEARCH_EPS
    return gap > SAME_SEARCH_EPS


def _raw_value(line: dict) -> float | None:
    """A line's value for the mover, unclamped: a mate is ±(1000 − n), else cp / 100, else the pawn score."""
    mate = line.get("mate")
    if isinstance(mate, int) and not isinstance(mate, bool):
        return (1000.0 - abs(mate)) if mate > 0 or (mate == 0 and (line.get("score") or 0) > 0) else (-1000.0 + abs(mate))
    if _is_num(line.get("cp")):
        return float(line["cp"]) / 100
    return float(line["score"]) if _is_num(line.get("score")) else None


def _ended_on_board(sheet: dict) -> bool:
    played = ((sheet.get("engine") or {}).get("played") or {}).get("uci")
    try:
        board = chess.Board((sheet.get("context") or {}).get("fen"))
        if played:
            board.push(chess.Move.from_uci(played))
    except (TypeError, ValueError):
        return False
    return bool(played) and board.is_game_over(claim_draw=False)


@invariant("R1", "no_worse_recommendation",
           "A move the card or the fact panel offers (best, alternatives; the panel's \"최선\" box and [대신 두어 보기] "
           "show the sheet's `engine.recommended`) is not worse than the played move: against the game "
           "result when the move ended the game or allowed the claimed draw (0.0), else against the played move's "
           "score in the same search when that line is a completed-depth line, else "
           "(played outside the MultiPV, or its line is stale: shallower than MultiPV 1) against the after-search with a "
           "1.0 tolerance, reported separately. Alternatives "
           "are offered as also fine and may be up to 0.5 below.",
           blocking=True, group="rec")
def no_worse_recommendation(corpus: Corpus) -> Result:
    res = Result()
    for game, ply, sheet in _sheets(corpus, res):
        engine = sheet.get("engine") or {}
        j = engine.get("judgement") or {}
        played = engine.get("played") or {}
        reference = _played_reference(sheet)
        if reference is None:
            res.skip("no judgement")
            continue
        got, source = reference
        res.count(f"reference:{source}")
        offered: list[tuple[str, str]] = []           # (where, uci)
        for line in sheet.get("fact_lines") or []:
            if line.get("kind") in ("best", "alternatives"):
                for move in line.get("moves") or []:
                    # Only the offered moves (roles best/alt), not the continuation of the line.
                    if move.get("role") in ("best", "alt") and move.get("uci") != played.get("uci"):
                        offered.append((f"card:{line['kind']}", move["uci"]))
        multipv = engine.get("multipv") or []
        # The panel shows the server's recommended move as is (`FactPanel.tsx`); it is checked, not re-derived.
        panel = engine.get("recommended") if isinstance(engine.get("recommended"), dict) else None
        if panel is not None and panel.get("uci"):
            offered.append(("panel:best", panel["uci"]))
        worst = None
        for where, uci in offered:
            score = _line_score(sheet, uci)
            if score is None:
                res.count("offered move without a score")
                continue
            if where == "card:alternatives":
                # Alternatives are offered as "also fine" (within 0.5 of best), not as better than the played move.
                margin = AFTER_SEARCH_TOLERANCE if source == "after_search" else WORSE_BY
            else:
                margin = {"result": SAME_SEARCH_EPS, "same_search": SAME_SEARCH_EPS,
                          "after_search": AFTER_SEARCH_TOLERANCE}[source]
            if score < got - margin and (worst is None or score < worst[1]):
                worst = (where, score)
        kind = ""
        if worst:
            kind = f"{worst[0]} vs {source}"
            first = multipv[0].get("score") if multipv else None
            if source == "same_search" and _is_num(first) and got >= float(first):
                # A completed-depth played line at or above MultiPV 1 while another move is offered as best.
                kind = f"{worst[0]}: played >= MultiPV-1 score"
            res.count(f"worse:{kind}")
        res.check(worst is None, game.id, kind,
                  **_public(game, ply, sheet, offered_eval=None if worst is None else round(worst[1], 2),
                            reference=round(got, 2), draw=j.get("draw")))
    return res


MATERIAL_RE = re.compile(r"물량은 (?:같아요|내가 (\d+)점 (앞서요|뒤져요))")
ISOLATED_RE = re.compile(r"(내|상대) ([a-h][1-8]) 폰은 옆 파일에 같은 편 폰이 없는 고립된")
OPEN_FILE_RE = re.compile(r"(내|상대) 폰이 없는 ([a-h])파일에 (내|상대) (킹|퀸|룩|비숍|나이트|폰)(?:이|가) 있")
PIECE_TYPE = {"킹": chess.KING, "퀸": chess.QUEEN, "룩": chess.ROOK, "비숍": chess.BISHOP, "나이트": chess.KNIGHT,
              "폰": chess.PAWN}
VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9, chess.KING: 0}


def _viewer_color(sheet: dict) -> bool:
    context = sheet.get("context") or {}
    if context.get("viewer_color") in ("white", "black"):
        return context["viewer_color"] == "white"
    return context.get("side_to_move") == "white"


def _positional_board(sheet: dict) -> chess.Board | None:
    """The board the weakness lines describe (`positional.basis`)."""
    context = sheet.get("context") or {}
    try:
        board = chess.Board(context.get("fen"))
    except (TypeError, ValueError):
        return None
    played = (sheet.get("engine") or {}).get("played") or {}
    if (sheet.get("positional") or {}).get("basis") == "after_played" and played.get("uci"):
        board.push(chess.Move.from_uci(played["uci"]))
    return board


def _board_claim_problems(sheet: dict, text: str) -> list[str]:
    problems = []
    viewer = _viewer_color(sheet)
    before = chess.Board((sheet.get("context") or {}).get("fen"))
    for match in MATERIAL_RE.finditer(text):
        diff = sum(VALUE[p.piece_type] * (1 if p.color == viewer else -1) for p in before.piece_map().values())
        said = 0 if match.group(1) is None else int(match.group(1)) * (1 if match.group(2) == "앞서요" else -1)
        if said != diff:
            problems.append("material")
    board = _positional_board(sheet)
    if board is None:
        return problems
    for match in ISOLATED_RE.finditer(text):
        color = viewer if match.group(1) == "내" else not viewer
        square = chess.parse_square(match.group(2))
        piece = board.piece_at(square)
        file_ = chess.square_file(square)
        neighbours = [f for f in (file_ - 1, file_ + 1) if 0 <= f < 8]
        has_neighbour = any(board.piece_at(chess.square(f, r)) == chess.Piece(chess.PAWN, color)
                            for f in neighbours for r in range(8))
        if piece != chess.Piece(chess.PAWN, color) or has_neighbour:
            problems.append("isolated pawn")
    for match in OPEN_FILE_RE.finditer(text):
        owner = viewer if match.group(1) == "내" else not viewer
        other = viewer if match.group(3) == "내" else not viewer
        file_ = "abcdefgh".index(match.group(2))
        squares = [chess.square(file_, r) for r in range(8)]
        own_pawn = any(board.piece_at(s) == chess.Piece(chess.PAWN, owner) for s in squares)
        piece = chess.Piece(PIECE_TYPE[match.group(4)], other)
        if own_pawn or not any(board.piece_at(s) == piece for s in squares):
            problems.append("pawnless file")
    return problems


@invariant("C1", "card_board_claims",
           "Sentences that state a board fact are true on the board: piece on a square (also named by letter, "
           "\"Rd1\"), legal moves and the material balance (verify.py detectors); the material sentence, isolated "
           "pawns and \"폰이 없는 X파일\" (checked here from the board).",
           blocking=True, group="card")
def card_board_claims(corpus: Corpus) -> Result:
    from ...llm.verify import verify

    res = Result()
    for game, ply, sheet in _sheets(corpus, res):
        text = card_text(sheet)
        problems = []
        for issue in verify(text, sheet)["issues"]:
            # verify reads "the most cramped one is Rd1" as a piece-on-square claim, so its answer is used as is.
            if issue["kind"] in ("piece_mismatch", "illegal_move", "material_mismatch"):
                problems.append(issue["kind"])
        problems += _board_claim_problems(sheet, text)
        for p in problems:
            res.count(p)
        res.check(not problems, game.id, ", ".join(sorted(set(problems))), **_public(game, ply, sheet))
    return res


DECIMAL_RE = re.compile(r"(?<![\w.])([+\-−]?)(\d+\.\d)(?!\d)")
POINTS_RE = re.compile(r"(?<![\d.])(\d+)점")
DECIDED_LINE_RE = re.compile(r"[+−]5\.0 이(?:상|하)")
"""The one fixed number the renderer writes (the decided-position line, `honesty.winning`); allowed only there."""


def _is_num(value) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _viewer(sheet: dict, value):
    """A mover-POV number in the viewer's view (`context.mover_is_viewer`, true when unknown)."""
    if value is None:
        return None
    return value if (sheet.get("context") or {}).get("mover_is_viewer", True) else -value


def _sheet_field(path: str):
    def get(sheet: dict):
        node = sheet
        for part in path.split("."):
            node = node.get(part) if isinstance(node, dict) else None
        return node
    return get


_J = "engine.judgement"
SHEET_SOURCES = {
    # (sentence key, "<prefix>.*" or "*"; param) -> (the sheet field it renders, getter); values must match exactly.
    ("*", "drop"): (f"{_J}.drop", _sheet_field(f"{_J}.drop")),
    ("honesty.*", "score"): (f"{_J}.score_before (viewer's view)",
                             lambda sh: _viewer(sh, _sheet_field(f"{_J}.score_before")(sh))),
    ("honesty.*", "mate"): (f"{_J}.mate_before (viewer's view)",
                            lambda sh: _viewer(sh, _sheet_field(f"{_J}.mate_before")(sh))),
    ("conclusion.decided", "score"): (f"{_J}.score_before (viewer's view)",
                                      lambda sh: _viewer(sh, _sheet_field(f"{_J}.score_before")(sh))),
    ("conclusion.decided", "mate"): (f"{_J}.mate_before (viewer's view)",
                                     lambda sh: _viewer(sh, _sheet_field(f"{_J}.mate_before")(sh))),
    ("threat", "gain"): ("threats.before_my_move.gain", _sheet_field("threats.before_my_move.gain")),
    ("evidence.threat", "gain"): ("threats.before_my_move.gain", _sheet_field("threats.before_my_move.gain")),
    ("threat_after", "gain"): ("threats.after_played.gain", _sheet_field("threats.after_played.gain")),
    ("evidence.threat_after", "gain"): ("threats.after_played.gain", _sheet_field("threats.after_played.gain")),
    ("tail.lose_material", "gain"): ("tactics.refutation.gain", _sheet_field("tactics.refutation.gain")),
    ("tail.net_loss", "gain"): ("tactics.refutation.gain", _sheet_field("tactics.refutation.gain")),
    ("gain.material", "gain"): ("tactics.missed.gain", _sheet_field("tactics.missed.gain")),
}
COUNT_PARAMS = {
    # Integer counts, not evaluations; the board-checkable one (material) is checked in C1.
    ("delta_value.development", "score"), ("delta_value.king_safety", "count"), ("delta_value.material", "diff"),
    ("delta_value.passed_pawns", "count"), ("delta_value.space", "own"), ("delta_value.space", "other"),
    ("evidence.revealed", "moves"), ("evidence.width", "count"), ("width", "count"), ("width", "moves"),
    ("feature.king", "attackers"), ("feature.material", "diff"), ("feature.worst_piece", "mobility"),
    ("positional.passed_pawn", "to_go"), ("positional.rook_seventh", "pawns"), ("positional.weak_pawn", "attackers"),
    ("positional.weak_pawn", "defenders"), ("shelter.damaged", "count"), ("motif_body.mate", "mate_in"),
}
"""Every numeric plan parameter must be in `SHEET_SOURCES` or here; a new one fails C2 as "unmapped" until added."""


def _source(key: str, param: str):
    for k in (key, f"{key.split('.')[0]}.*", "*"):
        if (k, param) in SHEET_SOURCES:
            return SHEET_SOURCES[(k, param)]
    return None


def _plan_problems(plan, sheet: dict) -> tuple[list[str], set[str], set[str]]:
    """(problems, formatted plan numbers, sentence keys) for one plan; each numeric parameter is checked against its
    sheet field (`SHEET_SOURCES`) or as an integer count (`COUNT_PARAMS`)."""
    from ...analysis.severity import format_pawns
    from ...card import select
    problems: list[str] = []
    numbers: set[str] = set()
    keys: set[str] = set()
    for sentence in select.walk_sentences(plan):
        key, params = sentence["key"], sentence["params"]
        keys.add(key)
        mate = params.get("mate") if _is_num(params.get("mate")) else None
        for name, value in params.items():
            if not _is_num(value):
                continue
            source = _source(key, name)
            if source is not None:
                field, getter = source
                want = getter(sheet)
                if not _is_num(want) or round(float(want), 2) != round(float(value), 2):
                    problems.append(f"plan {key}.{name} != {field}")
            elif (key, name) in COUNT_PARAMS:
                if not float(value).is_integer():
                    problems.append(f"count {key}.{name} not an integer")
            else:
                problems.append(f"unmapped numeric param {key}.{name}")
            numbers.add(format_pawns(value))
            numbers.add(format_score(value))
            if name == "score" and mate is not None:
                numbers.add(format_score(value, int(mate)))
            if float(value).is_integer():
                numbers.update({str(int(value)), str(abs(int(value)))})
    return problems, numbers, keys


def _text_problems(text: str, numbers: set[str], keys: set[str]) -> list[str]:
    if "honesty.winning" in keys:
        text = DECIDED_LINE_RE.sub("", text)
    bad = []
    for match in DECIMAL_RE.finditer(text):
        token = match.group(1).replace("-", "−") + match.group(2)
        if token not in numbers:
            bad.append(f"text {token}")
    for match in POINTS_RE.finditer(text):
        if match.group(1) not in numbers:
            bad.append(f"text {match.group(1)}점")
    return bad


@invariant("C2", "card_numbers_match_sheet",
           "Card numbers are exact end to end: every numeric plan parameter equals the sheet field it renders "
           "(explicit map; unmapped numeric parameters fail), and every number in the line's text is exactly that "
           "parameter formatted (no tolerance; the only fixed number is ±5.0 in the decided-position sentence).",
           blocking=True, group="card")
def card_numbers_match_sheet(corpus: Corpus) -> Result:
    from ...card import select

    res = Result()
    for game, ply, sheet in _sheets(corpus, res):
        plans = select.fact_line_plans(sheet)
        lines = sheet.get("fact_lines") or []
        problems: list[str] = []
        if len(plans) != len(lines):
            problems.append("plans and lines differ in number")
        else:
            for plan, line in zip(plans, lines):
                plan_problems, numbers, keys = _plan_problems(plan, sheet)
                problems += plan_problems + _text_problems(line.get("text") or "", numbers, keys)
        plan_problems, numbers, keys = _plan_problems(select.answer_plan(sheet), sheet)
        problems += plan_problems + _text_problems(sheet.get("_answer") or "", numbers, keys)
        for p in problems:
            res.count(p)
        res.check(not problems, game.id, "; ".join(sorted(set(problems)))[:120],
                  **_public(game, ply, sheet, numbers=len(problems)))
    return res


@invariant("C3", "card_label_matches_row",
           "The card's judgement label for a ply equals the stored row the move list and graph badges show.",
           group="card")
def card_label_matches_row(corpus: Corpus) -> Result:
    res = Result()
    for game, ply, sheet in _sheets(corpus, res):
        row = game.rows.get(ply)
        j = ((sheet.get("engine") or {}).get("judgement") or {})
        if row is None or j.get("label") is None or row.get("label") is None:
            res.skip("no label on one side")
            continue
        same = j["label"] == row["label"]
        if not same:
            res.count(f"{row['label']}->{j['label']}")
        res.check(same, game.id, "badge vs card", **_public(game, ply, sheet, row_label=row["label"]))
    return res


__all__: list[str] = []
