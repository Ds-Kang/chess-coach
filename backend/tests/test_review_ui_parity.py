"""Pure computations of the review-screen pieces, ported to Python and compared.

Values are checked with formulas ported from the TS as is, and the TS source is checked textually for the same formula and
JSON keys (values from `shared/*.json`): converging arrow end gaps, hold-to-repeat intervals, material text, preview box
placement and mark contrast. With `node`, `ts_harness.mjs` also runs the real TS (`RealTsTest`) and compares it with the ports."""
from __future__ import annotations

import json
import math
import re
import unittest
from pathlib import Path

import chess

from tests.colour import contrast, over
from tests.ts_bridge import CHESS_JS, run_harness

REPO = Path(__file__).resolve().parents[2]
SHARED = REPO / "shared"
FRONT = REPO / "frontend" / "src"


def _json(name: str) -> dict:
    return json.loads((SHARED / f"{name}.json").read_text(encoding="utf-8"))


def _ts(rel: str) -> str:
    return (FRONT / rel).read_text(encoding="utf-8")


def _js_round(x: float) -> int:
    """JS `Math.round` (halves go towards +inf). Python's `round` goes to even, so it differs."""
    return math.floor(x + 0.5)


# Arrows converging on one square (coords.ts)

def _center(sq: str) -> tuple[float, float]:
    """`squareCenter(sq, flip=false)`: square side 1.0, rank 8 on top."""
    f = ord(sq[0]) - 97
    r = int(sq[1]) - 1
    return 0.5 + f, 0.5 + (7 - r)


def _n(v: float) -> float:
    """coords.ts `n()`: 4 decimal places (Math.round)."""
    return _js_round(v * 10000) / 10000


# coords.ts `END_GAP`: the default tip offset from the target square's centre.
END_GAP = 0.2


def converge_end_gaps(arrows, max_angle_deg, spacing, tip_inside, base=None):
    """`convergeEndGaps` ported as is. arrows = [(from, to, head_length)], most important first."""
    base = END_GAP if base is None else base
    cos_limit = math.cos(max_angle_deg * math.pi / 180)
    placed = []
    out = []
    for frm, to, head in arrows:
        ax, ay = _center(frm)
        bx, by = _center(to)
        dist = math.hypot(bx - ax, by - ay)
        if dist < 1e-6:
            out.append(base)
            continue
        ux, uy = (bx - ax) / dist, (by - ay) / dist
        gap = base
        for _ in range(len(placed) + 1):
            clash = next((p for p in placed
                          if p["to"] == to and p["ux"] * ux + p["uy"] * uy > cos_limit
                          and gap < p["gap"] + p["head"] + spacing
                          and p["gap"] < gap + head + spacing), None)
            if clash is None:
                break
            gap = clash["gap"] + clash["head"] + spacing
        edge = 0.5 / max(abs(ux), abs(uy))
        gap = max(base, min(gap, edge - tip_inside))
        placed.append({"to": to, "ux": ux, "uy": uy, "gap": gap, "head": head})
        out.append(_n(gap))
    return out


def arrow_end_gap(frm: str, to: str, end_gap: float | None = None, start_gap: float | None = None) -> float:
    """The end gap `arrowPath` actually uses (after clamping)."""
    ax, ay = _center(frm)
    bx, by = _center(to)
    dist = math.hypot(bx - ax, by - ay)
    start = min(0.3 if start_gap is None else start_gap, dist * 0.35)
    return min(END_GAP if end_gap is None else end_gap, max(dist * 0.2, dist - start - 0.4))


SOLID_HEAD = max(0.26, 0.10 * 2.6) * 1.0      # solid 0.10 · head_scale 1
GHOST_HEAD = max(0.26, 0.06 * 2.6) * 0.7      # ghost 0.06 · head_scale 0.7
SQUARES = [f + r for f in "abcdefgh" for r in "12345678"]


class ConvergeArrowsTest(unittest.TestCase):
    def setUp(self) -> None:
        conv = _json("viz_palette")["converge"]
        self.max_angle = conv["max_angle_deg"]
        self.spacing = conv["spacing"]
        self.tip_inside = conv["tip_inside"]

    def gaps(self, arrows):
        return converge_end_gaps(arrows, self.max_angle, self.spacing, self.tip_inside)

    def test_palette_values(self):
        self.assertEqual((self.max_angle, self.spacing, self.tip_inside), (90, 0.08, 0.22))

    def test_best_nxe5_and_played_dxe5(self):
        """Best Nf3xe5 (solid) and grey played move d4xe5 (ghost) meet at about 72 degrees: the played move stops outside
        the first arrowhead."""
        gaps = self.gaps([("f3", "e5", SOLID_HEAD), ("d4", "e5", GHOST_HEAD)])
        self.assertEqual(gaps[0], END_GAP)
        # Outside the first arrowhead (0.54) is farther than square edge − 0.22 = 0.4871 (diagonal), so it stops at
        # that limit. The arrowhead spans still separate.
        self.assertEqual(gaps[1], 0.4871)
        self.assertGreater(gaps[1], END_GAP + SOLID_HEAD)
        # arrowPath does not shave that gap (even from the adjacent diagonal square an arrowhead + short shaft remain).
        self.assertAlmostEqual(arrow_end_gap("d4", "e5", gaps[1]), gaps[1], places=6)

    def test_rook_down_the_file_stays_inside_the_target_square(self):
        """Pulling Rd8→d5 back by 0.54 puts the arrowhead on d6 (reads as Rd6). It stops at square edge
        0.5 − 0.22 = 0.28 — the ghost arrowhead (0.18) lies entirely inside d5."""
        gaps = self.gaps([("f6", "d5", SOLID_HEAD), ("d8", "d5", GHOST_HEAD)])
        self.assertEqual(gaps, [END_GAP, 0.28])
        self.assertLessEqual(gaps[1] + GHOST_HEAD, 0.5)

    def test_unrelated_arrows_keep_the_default_gap(self):
        self.assertEqual(self.gaps([("f3", "e5", SOLID_HEAD), ("d4", "d5", GHOST_HEAD)]), [END_GAP, END_GAP])   # other square
        self.assertEqual(self.gaps([("e1", "e5", SOLID_HEAD), ("e8", "e5", GHOST_HEAD)]), [END_GAP, END_GAP])   # opposite
        self.assertEqual(self.gaps([("e1", "e5", SOLID_HEAD), ("a5", "e5", GHOST_HEAD)]), [END_GAP, END_GAP])   # exactly 90
        self.assertEqual(self.gaps([("e2", "e4", SOLID_HEAD)]), [END_GAP])

    def test_order_is_importance(self):
        """The first arrow reaches the square centre — swapping the order swaps which one backs off."""
        a = self.gaps([("f3", "e5", SOLID_HEAD), ("d4", "e5", GHOST_HEAD)])
        b = self.gaps([("d4", "e5", GHOST_HEAD), ("f3", "e5", SOLID_HEAD)])
        self.assertEqual(a[0], END_GAP)
        self.assertEqual(b[0], END_GAP)
        self.assertGreater(a[1], END_GAP)
        self.assertGreater(b[1], END_GAP)

    def test_three_arrows_step_outward(self):
        """Three converging arrows step outward in turn. Capped by the in-square limit they stop at the same distance,
        but their directions differ so the tips are apart."""
        gaps = self.gaps([("e1", "e5", SOLID_HEAD), ("d3", "e5", GHOST_HEAD), ("f3", "e5", GHOST_HEAD)])
        self.assertEqual(gaps, [END_GAP, 0.339, 0.339])
        # g3 is at a right angle to c3 so it does not clash with c3, but it clashes with the backed-off d3 arrowhead and
        # moves outside it (to the in-square limit).
        self.assertEqual(self.gaps([("c3", "e5", SOLID_HEAD), ("d3", "e5", GHOST_HEAD), ("g3", "e5", GHOST_HEAD)]),
                         [END_GAP, 0.339, 0.4871])

    def test_every_pair_into_e5_separates_or_stops_inside(self):
        """Every pair of arrows into e5 (under 90 degrees): the arrowheads separate by distance from the centre, or
        stop at the in-square limit."""
        for first in SQUARES:
            for second in SQUARES:
                if "e5" in (first, second) or first == second:
                    continue
                with self.subTest(first=first, second=second):
                    g1, g2 = self.gaps([(first, "e5", SOLID_HEAD), (second, "e5", GHOST_HEAD)])
                    self.assertEqual(g1, END_GAP)
                    ax, ay = _center(first)
                    bx, by = _center(second)
                    tx, ty = _center("e5")
                    u = ((tx - ax), (ty - ay))
                    v = ((tx - bx), (ty - by))
                    cos = (u[0] * v[0] + u[1] * v[1]) / (math.hypot(*u) * math.hypot(*v))
                    if cos <= math.cos(math.radians(self.max_angle)) + 1e-12:
                        self.assertEqual(g2, END_GAP)
                        continue
                    edge = 0.5 / max(abs(v[0]), abs(v[1])) * math.hypot(*v)
                    separated = g2 >= g1 + SOLID_HEAD + self.spacing - 1e-4
                    capped = abs(g2 - (edge - self.tip_inside)) < 1e-4
                    self.assertTrue(separated or capped, (g1, g2, edge))
                    self.assertLessEqual(g2, edge - self.tip_inside + 1e-4)     # tip stays in the target square

    def test_default_arrows_are_unchanged(self):
        """Arrows without an end gap (most of them) keep END_GAP — the clamping formula leaves the default alone."""
        for frm in SQUARES:
            for to in SQUARES:
                if frm == to:
                    continue
                with self.subTest(frm=frm, to=to):
                    self.assertEqual(arrow_end_gap(frm, to), END_GAP)

    def test_frontend_has_the_same_rule(self):
        coords = _ts("board/coords.ts")
        self.assertIn("export function convergeEndGaps", coords)
        self.assertIn("p.ux * ux + p.uy * uy > cosLimit", coords)
        self.assertIn("gap = clash.gap + clash.head + opts.spacing", coords)
        self.assertIn("const edge = 0.5 / Math.max(Math.abs(ux), Math.abs(uy))", coords)
        self.assertIn("gap = Math.max(base, Math.min(gap, edge - opts.tipInside))", coords)
        self.assertIn("Math.max(dist * 0.2, dist - startGap - MIN_SHAFT_AND_HEAD)", coords)
        self.assertIn("const MIN_SHAFT_AND_HEAD = 0.4", coords)
        self.assertIn(f"export const END_GAP = {END_GAP}", coords)
        palette = _ts("lib/palette.ts")
        self.assertIn("tipInside: palette.converge.tip_inside", palette)
        self.assertIn("maxAngleDeg: palette.converge.max_angle_deg", palette)
        for rel in ("board/BoardOverlay.tsx", "board/MiniBoard.tsx"):
            with self.subTest(rel=rel):
                self.assertIn("convergeEndGaps(", _ts(rel))
                self.assertIn("CONVERGE", _ts(rel))


# Hold to repeat (lib/holdRepeat.ts)

def hold_repeat_delay(done: int, first: int, nxt: int, factor: float, floor: int) -> int:
    """`holdRepeatDelay` ported as is."""
    if done <= 0:
        return first
    return max(floor, _js_round(nxt * factor ** (done - 1)))


class HoldRepeatTest(unittest.TestCase):
    def setUp(self) -> None:
        ux = _json("ux_budget")
        self.args = (ux["hold_repeat_first_ms"], ux["hold_repeat_next_ms"], ux["hold_repeat_factor"],
                     ux["hold_repeat_floor_ms"])

    def test_issue_values(self):
        """First repeat at 500ms, speeding up to a 100ms floor."""
        self.assertEqual(self.args, (500, 350, 0.9, 100))

    def test_schedule(self):
        delays = [hold_repeat_delay(k, *self.args) for k in range(16)]
        self.assertEqual(delays, [500, 350, 315, 284, 255, 230, 207, 186, 167, 151, 136, 122, 110, 100, 100, 100])
        # Only shrinks (only speeds up) and never goes below the floor.
        self.assertTrue(all(a >= b for a, b in zip(delays, delays[1:])))
        self.assertEqual(min(hold_repeat_delay(k, *self.args) for k in range(200)), 100)
        # Holding time until the floor: about 3 s (as ux_budget notes_ko says).
        until_floor = sum(hold_repeat_delay(k, *self.args) for k in range(13))
        self.assertTrue(2900 <= until_floor <= 3200, until_floor)

    def test_note_counts_numeric_keys(self):
        ux = _json("ux_budget")
        numeric = [k for k, v in ux.items() if k != "version" and isinstance(v, (int, float))]
        self.assertIn(f"The {len(numeric)} numeric keys at the top", ux["note_ko"])
        for key in ("hold_repeat_first_ms", "hold_repeat_next_ms", "hold_repeat_factor", "hold_repeat_floor_ms"):
            self.assertIn(key, ux["notes_ko"])

    def test_frontend_has_the_same_rule(self):
        ts = _ts("lib/holdRepeat.ts")
        self.assertIn("from '@shared/ux_budget.json'", ts)
        for key in ("hold_repeat_first_ms", "hold_repeat_next_ms", "hold_repeat_factor", "hold_repeat_floor_ms"):
            self.assertIn(key, ts)
        self.assertIn("if (done <= 0) return timing.firstMs", ts)
        self.assertIn("Math.max(timing.floorMs, Math.round(timing.nextMs * timing.factor ** (done - 1)))", ts)
        # A keyboard / assistive-tech press (detail 0) steps once; the click that follows a pointer press is dropped.
        self.assertIn("if (event.detail !== 0) return", ts)
        # Leaving the button while held stops it (dragging out must not keep stepping).
        self.assertIn("return { onPointerDown, onPointerLeave: stop, onClick, onContextMenu }", ts)
        for event in ("'pointerup'", "'pointercancel'", "'blur'", "'visibilitychange'"):
            self.assertIn(f"addEventListener({event}", ts)
        self.assertIn("useEffect(() => stop, [stop])", ts)
        nav = _ts("panels/GameNav.tsx")
        self.assertEqual(nav.count("useHoldRepeat("), 2)                 # only previous/next repeat
        for key in ('aria-keyshortcuts="ArrowLeft"', 'aria-keyshortcuts="ArrowRight"',
                    'aria-keyshortcuts="Home"', 'aria-keyshortcuts="End"'):
            self.assertIn(key, nav)


# Material text (lib/format.ts materialTrade + lib/chess.ts materialDiff)

ORDER = ["q", "r", "b", "n", "p"]
NAME_KO = {"q": "퀸", "r": "룩", "b": "비숍", "n": "나이트", "p": "폰"}


def material_diff(fen: str, me: str) -> tuple[dict, dict]:
    """`materialDiff(fen, me)`'s `byPiece` (what I have more of) and `theirs` (what the opponent has more of)."""
    board = chess.Board(fen)
    mine, theirs = {}, {}
    me_color = chess.WHITE if me == "white" else chess.BLACK
    for pt in chess.PIECE_TYPES:
        d = len(board.pieces(pt, me_color)) - len(board.pieces(pt, not me_color))
        sym = chess.piece_symbol(pt)
        if d > 0:
            mine[sym] = d
        elif d < 0:
            theirs[sym] = -d
    return mine, theirs


def _list_ko(counts: dict) -> str:
    return ", ".join(f"{NAME_KO[k]} {counts[k]}개" for k in ORDER if counts.get(k, 0) > 0)


def material_trade_ko(mine: dict, theirs: dict, mine_known: bool, viewer: str = "white") -> str:
    """`materialTrade` ported as is."""
    ours, other = _list_ko(mine), _list_ko(theirs)
    me = "내가" if mine_known else ("백이" if viewer == "white" else "흑이")
    them = "상대가" if mine_known else ("흑이" if viewer == "white" else "백이")
    if ours and other:
        return f"{me} {ours}를 더 가졌고 {them} {other}를 더 가졌어요"
    if ours:
        return f"{me} {ours}를 더 가졌어요"
    if other:
        return f"{them} {other}를 더 가졌어요"
    return "기물이 서로 같아요"


# Hand-made positions (not taken from real games).
KNIGHT_VS_PAWNS = "4k3/pp6/8/8/8/8/8/4K1N1 w - - 0 1"         # white N / black 2 pawns
ROOK_VS_THREE = "r3k3/8/8/8/8/8/P7/1NB1K3 w - - 0 1"         # white B·N·P / black R
PAWNS_ONLY = "4k3/8/8/8/8/8/PP6/4K3 w - - 0 1"                # white 2 pawns
FIVE_PAWNS = "7k/8/8/2PPPPP1/8/8/8/K7 b - - 0 1"             # white 5 pawns (one icon + ×5)
BARE_KINGS = "4k3/8/8/8/8/8/8/4K3 w - - 0 1"
TEST_FENS = (KNIGHT_VS_PAWNS, ROOK_VS_THREE, PAWNS_ONLY, FIVE_PAWNS, BARE_KINGS)


class MaterialTextTest(unittest.TestCase):
    def test_knight_for_two_pawns(self):
        """Black (me) has two pawns more, White a knight: the balance, never who gave what."""
        mine, theirs = material_diff(KNIGHT_VS_PAWNS, "black")
        self.assertEqual((mine, theirs), ({"p": 2}, {"n": 1}))
        self.assertEqual(material_trade_ko(mine, theirs, True), "내가 폰 2개를 더 가졌고 상대가 나이트 1개를 더 가졌어요")
        mine, theirs = material_diff(KNIGHT_VS_PAWNS, "white")
        self.assertEqual(material_trade_ko(mine, theirs, True), "내가 나이트 1개를 더 가졌고 상대가 폰 2개를 더 가졌어요")

    def test_value_order_and_lists(self):
        mine, theirs = material_diff(ROOK_VS_THREE, "white")
        self.assertEqual(material_trade_ko(mine, theirs, True),
                         "내가 비숍 1개, 나이트 1개, 폰 1개를 더 가졌고 상대가 룩 1개를 더 가졌어요")

    def test_one_side_only(self):
        self.assertEqual(material_trade_ko(*material_diff(PAWNS_ONLY, "white"), True), "내가 폰 2개를 더 가졌어요")
        self.assertEqual(material_trade_ko(*material_diff(PAWNS_ONLY, "black"), True), "상대가 폰 2개를 더 가졌어요")
        self.assertEqual(material_trade_ko(*material_diff(FIVE_PAWNS, "white"), True), "내가 폰 5개를 더 가졌어요")

    def test_not_my_game_names_the_colour(self):
        """Not my game: the point-of-view colour (white) is the subject, with the particle for a final consonant."""
        self.assertEqual(material_trade_ko(*material_diff(KNIGHT_VS_PAWNS, "white"), False),
                         "백이 나이트 1개를 더 가졌고 흑이 폰 2개를 더 가졌어요")
        self.assertEqual(material_trade_ko(*material_diff(PAWNS_ONLY, "white"), False), "백이 폰 2개를 더 가졌어요")
        self.assertEqual(material_trade_ko(*material_diff(PAWNS_ONLY, "black"), False, "black"),
                         "백이 폰 2개를 더 가졌어요")

    def test_equal(self):
        self.assertEqual(material_trade_ko(*material_diff(BARE_KINGS, "white"), True), "기물이 서로 같아요")

    def test_haeyo_and_no_percent(self):
        for fen in TEST_FENS:
            for me in ("white", "black"):
                for known in (True, False):
                    with self.subTest(fen=fen, me=me, known=known):
                        text = material_trade_ko(*material_diff(fen, me), known, me)
                        self.assertTrue(text.endswith("요"), text)
                        self.assertNotIn("%", text)

    def test_frontend_has_the_same_rule(self):
        fmt = _ts("lib/format.ts")
        self.assertIn("export const MATERIAL_ORDER = ['q', 'r', 'b', 'n', 'p'] as const", fmt)
        self.assertIn("m.review.material.trade(mineKnown ? 'me' : viewer, materialList(mine), materialList(theirs))", fmt)
        # The words are the Korean pack's.
        self.assertIn("{ p: '폰', n: '나이트', b: '비숍', r: '룩', q: '퀸', k: '킹' }", _ts("i18n/ko/board.ts"))
        ko = _ts("i18n/ko/review.ts")
        self.assertIn("`${board.piece[piece]} ${n}개`", ko)
        self.assertIn("items.join(', ')", ko)
        self.assertIn("`${me} ${mine}를 더 가졌고 ${them} ${theirs}를 더 가졌어요`", ko)
        self.assertIn("`${me} ${mine}를 더 가졌어요`", ko)
        self.assertIn("`${them} ${theirs}를 더 가졌어요`", ko)
        self.assertIn("'기물이 서로 같아요'", ko)
        chess_ts = _ts("lib/chess.ts")
        self.assertIn("else if (n < 0) theirs[k] = -n", chess_ts)
        panel = _ts("panels/MaterialBalance.tsx")
        self.assertIn("materialTrade(diff.byPiece, diff.theirs, myColorKnown, myColor)", panel)
        self.assertIn('className="visually-hidden"', panel)


# Contrast of new marks

def _tokens(css: str, selector: str) -> dict[str, str]:
    """Reads only `--name: #hex;` from one styles.css block (`:root {` / `:root[data-theme='dark'] {`)."""
    start = css.index(selector + " {")
    body = css[start:css.index("\n}", start)]
    return dict(re.findall(r"(--[\w-]+):\s*(#[0-9a-fA-F]{6})\s*;", body))


class NewMarkContrastTest(unittest.TestCase):
    def setUp(self) -> None:
        self.palette = _json("viz_palette")
        css = _ts("ui/theme.css") + _ts("styles/board.css")
        light = _tokens(css, ":root")
        dark = {**light, **_tokens(css, ":root[data-theme='dark']")}
        self.themes = {"light": light, "dark": dark}
        self.css = css

    def test_material_chip(self):
        """Material piece icons sit on a chip in the board's light-square colour (any theme): black pieces, the
        outline of white pieces (black) and the "×N" text."""
        chip = self.palette["board"]["light"]
        self.assertGreaterEqual(contrast("#000000", chip), 3.0)          # piece (icon)
        self.assertIn("color: #1c1c1c;", self.css)
        self.assertGreaterEqual(contrast("#1c1c1c", chip), 4.5)          # ×N text
        self.assertIn("style={{ background: BOARD_COLORS.light }}", _ts("panels/MaterialBalance.tsx"))

    def test_mini_board_badge(self):
        """Judgement badge on the preview board: the glyph uses `inkOn` (black or white, whichever is higher) at
        4.5:1 or more; the 85% black outline is 3:1 or more on both square colours."""
        board = self.palette["board"]
        for label in ("inaccuracy", "mistake", "blunder", "book"):
            colour = self.palette["judgement"][label]["color"]
            with self.subTest(label=label):
                self.assertGreaterEqual(max(contrast("#000000", colour), contrast("#FFFFFF", colour)), 4.5)
        for square in ("light", "dark"):
            with self.subTest(square=square):
                self.assertGreaterEqual(contrast(over("#000000", 0.85, board[square]), board[square]), 3.0)
        graph = _ts("panels/EvalGraph.tsx")
        self.assertIn("text: inkOn(s.color)", graph)
        mini = _ts("board/MiniBoard.tsx")
        self.assertIn('stroke="#000000"', mini)
        self.assertIn("strokeOpacity={0.85}", mini)

    def test_nav_icons_and_preview_text(self):
        """Game-stepping icons (currentColor = text colour) and preview text are 4.5:1 or more on the raised surface
        (--bg-raised) — in both themes."""
        for theme, tok in self.themes.items():
            for fg in ("--text", "--text-muted"):
                with self.subTest(theme=theme, fg=fg):
                    self.assertGreaterEqual(contrast(tok[fg], tok["--bg-raised"]), 4.5)
        self.assertIn('stroke="currentColor"', _ts("panels/GameNav.tsx"))


# Preview box placement (lib/placement.ts)

def place_above_or_below(anchor_x, avoid_top, avoid_bottom, width, height, vw, vh, top=0, margin=8, gap=8):
    """`placeAboveOrBelow` ported as is."""
    min_top = top + margin
    if width + 2 * margin > vw:
        return None
    left = min(max(anchor_x - width / 2, margin), vw - margin - width)
    max_bottom = vh - margin

    def fits(t):
        return min_top <= t and t + height <= max_bottom

    above = avoid_top - gap - height
    if fits(above):
        return {"left": _js_round(left), "top": _js_round(above), "side": "above"}
    below = avoid_bottom + gap
    if fits(below):
        return {"left": _js_round(left), "top": _js_round(below), "side": "below"}
    return None


def _place(anchor_x, avoid_top, avoid_bottom, width=194, height=272, vw=1366, vh=768, top=52):
    return dict(anchor_x=anchor_x, avoid_top=avoid_top, avoid_bottom=avoid_bottom, width=width, height=height,
                vw=vw, vh=vh, top=top)


# (description, input, expected). Defaults: box 194×272, screen 1366×768, header bottom at 52.
PLACEMENT_CASES = [
    ("graph low: above", _place(600, 585, 691), {"left": 503, "top": 305, "side": "above"}),
    ("graph high: below", _place(600, 199, 305), {"left": 503, "top": 313, "side": "below"}),
    # With focus on the slider, Space or the wheel can scroll the graph off screen.
    ("graph below the screen: above would end off-screen", _place(600, 1300, 1406), None),
    ("graph partly below: above ends at 800 > 760", _place(600, 1080, 1186, top=0), None),
    ("graph above the header: below would start under the header", _place(600, -400, -294), None),
    ("graph half above the top: below starts at 32 < 60", _place(600, -80, 24), None),
    ("no room either side", _place(600, 250, 520), None),
    ("left edge clamps to margin", _place(10, 585, 691), {"left": 8, "top": 305, "side": "above"}),
    ("right edge clamps to margin", _place(1360, 585, 691), {"left": 1164, "top": 305, "side": "above"}),
    ("phone: above the graph", _place(200, 618, 724, width=154, height=232, vw=390, vh=844),
     {"left": 123, "top": 378, "side": "above"}),
    ("too narrow", _place(100, 618, 724, width=380, height=232, vw=390, vh=844), None),
    ("exactly fits above", _place(600, 340, 446), {"left": 503, "top": 60, "side": "above"}),
    ("exactly fits below", _place(600, 380, 480, top=400), {"left": 503, "top": 488, "side": "below"}),
]


class PlacementTest(unittest.TestCase):
    def test_cases(self):
        for name, args, want in PLACEMENT_CASES:
            with self.subTest(name=name):
                self.assertEqual(place_above_or_below(**args), want)

    def test_never_covers_the_graph_or_leaves_the_screen(self):
        for graph_top in range(-500, 1400, 7):
            for anchor in (0, 300, 683, 1366):
                at = place_above_or_below(**_place(anchor, graph_top, graph_top + 106))
                if at is None:
                    continue
                with self.subTest(graph_top=graph_top, anchor=anchor):
                    bottom = at["top"] + 272
                    self.assertTrue(bottom <= graph_top - 8 or at["top"] >= graph_top + 106 + 8)
                    self.assertGreaterEqual(at["top"], 60)
                    self.assertLessEqual(bottom, 760)
                    self.assertGreaterEqual(at["left"], 8)
                    self.assertLessEqual(at["left"] + 194, 1358)

    def test_frontend_has_the_same_rule(self):
        ts = _ts("lib/placement.ts")
        self.assertIn("const fits = (top: number) => top >= minTop && top + height <= maxBottom", ts)
        self.assertIn("if (fits(above))", ts)
        self.assertIn("if (fits(below))", ts)


# Run the real TS (ts_harness.mjs)

class RealTsTest(unittest.TestCase):
    """Runs the frontend TS as is and compares it with the ported formulas and expected values. Skipped without
    node or on a Node without module hooks."""

    @classmethod
    def setUpClass(cls) -> None:
        calls: list[dict] = []
        cls.expect = {}

        def call(cid, module, fn, args, want):
            calls.append({"id": cid, "module": module, "fn": fn, "args": args})
            cls.expect[cid] = want

        conv = _json("viz_palette")["converge"]
        opts = {"maxAngleDeg": conv["max_angle_deg"], "spacing": conv["spacing"], "tipInside": conv["tip_inside"]}
        port = {"max_angle_deg": conv["max_angle_deg"], "spacing": conv["spacing"], "tip_inside": conv["tip_inside"]}
        # Arrows converging on one square: pairs into e5/d5 (solid + ghost) and triples.
        for to in ("e5", "d5"):
            for a in SQUARES:
                for b in SQUARES[::3]:
                    if to in (a, b) or a == b:
                        continue
                    want = converge_end_gaps([(a, to, SOLID_HEAD), (b, to, GHOST_HEAD)], **port)
                    call(f"conv:{a}:{b}:{to}", "board/coords.ts", "convergeEndGaps",
                         [[{"from": a, "to": to, "headLength": SOLID_HEAD},
                           {"from": b, "to": to, "headLength": GHOST_HEAD}], opts], want)
        for a, b, c in (("e1", "d3", "f3"), ("c3", "d3", "g3"), ("e1", "c3", "a5"), ("f3", "d4", "c6")):
            heads = ((a, SOLID_HEAD), (b, GHOST_HEAD), (c, GHOST_HEAD))
            want = converge_end_gaps([(s, "e5", h) for s, h in heads], **port)
            call(f"conv3:{a}{b}{c}", "board/coords.ts", "convergeEndGaps",
                 [[{"from": s, "to": "e5", "headLength": h} for s, h in heads], opts], want)
        # Hand-made edges (0.25 steps, so no float error; a large negative tipInside turns off the in-square limit):
        # different squares are left alone · spans that just touch do not clash (< vs <=) · a clash at the
        # backed-off spot backs off again.
        exact = {"maxAngleDeg": 90, "spacing": 0.25, "tipInside": -10, "baseGap": 0.25}

        def arrows(*pairs):
            return [{"from": f, "to": t, "headLength": 0.5} for f, t in pairs]

        call("edge:other-square", "board/coords.ts", "convergeEndGaps",
             [arrows(("e1", "e5"), ("d1", "e4")), exact], [0.25, 0.25])
        call("edge:touching", "board/coords.ts", "convergeEndGaps",
             [arrows(("e1", "e5"), ("c3", "e5"), ("a5", "e5")), exact], [0.25, 1.0, 0.25])
        call("edge:recheck", "board/coords.ts", "convergeEndGaps",
             [arrows(("e1", "e5"), ("c3", "e5"), ("d3", "e5")), exact], [0.25, 1.0, 1.75])
        # arrowPath end gap (clamped so an arrowhead + short shaft remain): distance from the target centre to the tip.
        for a, b, gap in (("d4", "e5", 0.4871), ("e4", "e5", 0.28), ("d8", "d5", 0.28), ("e2", "e4", None),
                          ("b1", "c3", None), ("a1", "h8", 0.4871), ("e4", "e5", 0.6)):
            call(f"path:{a}{b}:{gap}", "board/coords.ts", "arrowPath",
                 [a, b, False, {} if gap is None else {"endGap": gap}], ("tipdist", b, arrow_end_gap(a, b, gap)))
        # Importance order (used by BoardOverlay): solid first, then priority.
        order = [{"id": "g2", "emphasis": "ghost", "priority": 2}, {"id": "s", "emphasis": "solid", "priority": 3},
                 {"id": "g1", "emphasis": "ghost", "priority": 1}]
        call("order", "board/coords.ts", "byImportance", [order], ("ids", ["s", "g1", "g2"]))
        # Preview placement.
        for name, a, want in PLACEMENT_CASES:
            call(f"place:{name}", "lib/placement.ts", "placeAboveOrBelow", [{
                "anchorX": a["anchor_x"], "avoidTop": a["avoid_top"], "avoidBottom": a["avoid_bottom"],
                "box": {"width": a["width"], "height": a["height"]},
                "viewport": {"width": a["vw"], "height": a["vh"], "top": a["top"]}}], want)
        # Repeat intervals.
        ux = _json("ux_budget")
        timing = (ux["hold_repeat_first_ms"], ux["hold_repeat_next_ms"], ux["hold_repeat_factor"],
                  ux["hold_repeat_floor_ms"])
        for k in range(20):
            call(f"delay:{k}", "lib/holdRepeat.ts", "holdRepeatDelay", [k], hold_repeat_delay(k, *timing))
        # Material: materialDiff with the real chess.js, then materialTrade.
        for fen in TEST_FENS:
            for me in ("white", "black"):
                mine, theirs = material_diff(fen, me)
                if CHESS_JS.exists():
                    call(f"diff:{fen}:{me}", "lib/chess.ts", "materialDiff", [fen, me], ("diff", mine, theirs))
                for known in (True, False):
                    call(f"text:{fen}:{me}:{known}", "lib/format.ts", "materialTrade", [mine, theirs, known, me],
                         material_trade_ko(mine, theirs, known, me))
        hold = {
            "plain": {"until": 2000},
            "pointerup": {"event": "pointerup", "eventAt": 1000},
            "pointercancel": {"event": "pointercancel", "eventAt": 1000},
            "blur": {"event": "blur", "eventAt": 1000},
            "hidden": {"event": "hidden", "eventAt": 1000},
            "leave": {"event": "leave", "eventAt": 1000},
            "unmount": {"event": "unmount", "eventAt": 1000},
            "end": {"maxSteps": 3},
            "right": {"button": 2},
            "touch": {"pointerType": "touch", "until": 600},
            "key": {"click": 0},
            "after-pointer": {"click": 1},
        }
        calls += [{"id": f"hold:{k}", "scenario": "hold", **v} for k, v in hold.items()]
        cls.out = run_harness(calls)

    def _check(self, prefix: str) -> int:
        n = 0
        for cid, want in self.expect.items():
            if not cid.startswith(prefix):
                continue
            got = self.out[cid]
            with self.subTest(cid=cid):
                if isinstance(got, dict) and "error" in got:
                    self.fail(got["error"])
                if isinstance(want, tuple) and want[0] == "tipdist":
                    cx, cy = _center(want[1])
                    self.assertAlmostEqual(math.hypot(got["tip"]["x"] - cx, got["tip"]["y"] - cy), want[2], places=3)
                elif isinstance(want, tuple) and want[0] == "ids":
                    self.assertEqual([x["id"] for x in got], want[1])
                elif isinstance(want, tuple) and want[0] == "diff":
                    self.assertEqual((got["byPiece"], got["theirs"]), (want[1], want[2]))
                elif isinstance(want, list):
                    self.assertEqual(len(got), len(want))
                    for x, y in zip(got, want):
                        self.assertAlmostEqual(x, y, places=6)
                else:
                    self.assertEqual(got, want)
            n += 1
        return n

    def test_converge_matches_the_port(self):
        self.assertGreater(self._check("conv"), 900)

    def test_converge_edges(self):
        self.assertEqual(self._check("edge:"), 3)

    def test_arrow_path_end_gap(self):
        self.assertEqual(self._check("path:"), 7)

    def test_importance_order(self):
        self.assertEqual(self._check("order"), 1)

    def test_placement(self):
        self.assertEqual(self._check("place:"), len(PLACEMENT_CASES))

    def test_hold_delay(self):
        self.assertEqual(self._check("delay:"), 20)

    def test_material_text(self):
        self.assertEqual(self._check("text:"), 4 * len(TEST_FENS))

    def test_material_diff(self):
        if not CHESS_JS.exists():
            self.skipTest("frontend/node_modules/chess.js 가 없다(npm install 안 한 체크아웃) — materialDiff 는 옮긴 식만 확인한다")
        self.assertEqual(self._check("diff:"), 2 * len(TEST_FENS))

    def test_hold_repeat_releases(self):
        """Hold: starts after 500ms and speeds up. Release, cancel, window blur, hidden tab, leaving the button and
        unmount stop it and remove every pending timer and listener."""
        o = self.out
        self.assertEqual(o["hold:plain"]["steps"], [0, 500, 850, 1165, 1449, 1704, 1934])
        self.assertEqual(o["hold:plain"]["keys"], ["onClick", "onContextMenu", "onPointerDown", "onPointerLeave"])
        for name in ("pointerup", "pointercancel", "blur", "hidden", "leave", "unmount"):
            with self.subTest(name=name):
                r = o[f"hold:{name}"]
                self.assertEqual(r["steps"], [0, 500, 850], r)          # stopped at 1000ms, no step after
                self.assertEqual((r["timers"], r["listeners"]), (0, 0), r)
        self.assertEqual(o["hold:end"]["steps"], [0, 500, 850])        # stops at the fourth: nowhere left to go
        self.assertEqual(o["hold:end"]["timers"], 0)
        self.assertEqual(o["hold:right"]["steps"], [])                  # right mouse button is ignored
        self.assertEqual(o["hold:touch"]["steps"], [0, 500])            # same for a finger
        self.assertEqual(o["hold:key"]["steps"], [0])                   # Enter/Space (click detail 0) = once
        self.assertEqual(o["hold:after-pointer"]["steps"], [])          # the click after a pointer press is dropped

    def test_board_overlay_uses_the_importance_order(self):
        overlay = _ts("board/BoardOverlay.tsx")
        self.assertIn("const ordered = byImportance(", overlay)
        self.assertIn("convergeEndGaps(ordered.map(", overlay)


class TestFensAreComposed(unittest.TestCase):
    def test_fens_parse(self):
        for fen in TEST_FENS:
            with self.subTest(fen=fen):
                self.assertTrue(chess.Board(fen).is_valid())


if __name__ == "__main__":
    unittest.main()
