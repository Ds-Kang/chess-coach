"""Fact sheets for verifier tests, built on public games: Evergreen (1852), Carlsen–Rapport 2023, Tal–Larsen 1965.
Engine values were measured once with `build_factsheet_async` (`chat` budget) and copied by hand; no engine runs.
Scores are pawn scores from the mover's view.
"""
from __future__ import annotations

import copy

import chess


def _line(rank: int, san: str, uci: str, score: float, pv_san: list[str]) -> dict:
    return {"rank": rank, "san": san, "uci": uci, "cp": int(round(score * 100)), "mate": None, "score": score,
            "pv_san": pv_san, "pv_uci": []}


def _threat(moves_san: list[str], gain: float, kind: str = "capture") -> dict:
    return {"opp_best_if_null": list(moves_san), "moves_san": list(moves_san), "moves_uci": [],
            "gain": gain, "kind": kind, "targets": [], "captured_piece": None}


def _judgement(label: str, label_text: str, drop: float, score_before: float, score_after: float,
               best: str, played: str, ok_moves: list[str], near: bool = False,
               honesty: str = "") -> dict:
    return {"drop": drop, "label": label, "label_text": label_text, "badge": "",
            "near_threshold": near, "label_band": [label, label], "ok_moves": ok_moves,
            "honesty_text": honesty, "confidence": "high", "score_before": score_before,
            "score_after": score_after, "mate_before": None, "mate_after": None, "decided": None,
            "best_san": best, "played_san": played, "played_rank": None}


def _context(fen: str, *, viewer: str, phase: str) -> dict:
    mover = "white" if chess.Board(fen).turn else "black"
    return {"fen": fen, "my_color": mover, "side_to_move": mover, "viewer_color": viewer,
            "mover_is_viewer": viewer == mover, "phase": phase, "opening": {"eco": None, "name": None}}


def _sheet(context: dict, engine: dict, threats: dict, hanging: list[dict]) -> dict:
    return {
        "schema": "test",
        "context": context,
        "engine": engine,
        "threats": threats,
        "features": {"now": {}, "delta": []},
        "tactics": {"hanging": hanging},
        "engine_plan": {"maneuvers": [], "trades": [], "pawn_breaks": [], "castling": None},
        "counterfactual": None,
        "coverage": {"not_computed": []},
    }


def evergreen_qxf3() -> dict:
    """Evergreen Game, Black to play move 19: Qxf3 blunders (eval drops 5.16); White answers Rxe7+. Best Bd4."""
    fen = "1r2k1r1/pbppnp1p/1bn2P2/7q/Q7/B1PB1N2/P4PPP/3RR1K1 b - - 2 19"
    return _sheet(
        _context(fen, viewer="black", phase="middlegame"),
        {
            "multipv": [
                _line(1, "Bd4", "b6d4", -0.08, ["Bd4", "cxd4", "Qxf3", "Be4", "Rxg2+", "Kh1", "Rxh2+", "Kxh2"]),
                _line(2, "Qh3", "h5h3", -0.26, ["Qh3", "Bf1", "Qf5", "Kh1", "Bxf2", "Re2", "Bb6", "Rde1"]),
                _line(3, "Ba8", "b7a8", -0.68, ["Ba8", "Rxe7+"]),
            ],
            "played": {"san": "Qxf3", "uci": "h5f3", "rank": None, "cp": -524, "mate": None, "score": -5.24,
                       "pv_san": [], "pv_uci": [],
                       "refutation_san": ["Rxe7+", "Kd8", "Rxd7+", "Kc8", "Rd8+", "Kxd8", "Be2+", "Nd4"]},
            "judgement": _judgement("blunder", "큰 실수", 5.16, -0.08, -5.24, "Bd4", "Qxf3", ["Bd4", "Qh3"],
                                    honesty="평가가 5.2점 떨어져 '큰 실수'다. 사실 시트에 있는 근거만 댈 것."),
        },
        {
            "before_my_move": _threat(["Rxe7+", "Kd8", "Rxd7+", "Kc8"], 5.73),
            "after_best": None,
            "after_played": _threat(["Rxe7+", "Kd8", "Rxd7+", "Kc8"], 5.16),
            "what_best_prevents": "Rxe7+",
            "still_there_after_played": True,
        },
        [],
    )


def blitz_qe5() -> dict:
    """Carlsen–Rapport, Black to play move 50: Qe5 blunders (eval drops 5.05); White checks with Qb7+. Best h5."""
    fen = "8/2Q3p1/3P3p/1k6/1p5P/5PPK/1q6/8 b - - 1 50"
    return _sheet(
        _context(fen, viewer="black", phase="endgame"),
        {
            "multipv": [
                _line(1, "h5", "h6h5", -3.21, ["h5", "d7"]),
                _line(2, "Qb1", "b2b1", -3.20, ["Qb1", "d7", "h5", "Kg2", "Qd1", "Qb7+", "Kc4", "Qc6+"]),
                _line(3, "Qa1", "b2a1", -5.19, ["Qa1", "h5", "g6", "hxg6", "h5", "Qb7+", "Kc5", "Kh4"]),
            ],
            "played": {"san": "Qe5", "uci": "b2e5", "rank": None, "cp": -826, "mate": None, "score": -8.26,
                       "pv_san": [], "pv_uci": [],
                       "refutation_san": ["Qb7+", "Ka4", "Qa6+", "Kb3", "Qd3+", "Qc3", "Qd5+", "Qc4"]},
            "judgement": _judgement("blunder", "큰 실수", 5.05, -3.21, -8.26, "h5", "Qe5", ["h5", "Qb1"],
                                    honesty="평가가 5.1점 떨어져 '큰 실수'다. 사실 시트에 있는 근거만 댈 것."),
        },
        {
            "before_my_move": _threat(["d7", "Qd4", "d8=Q", "Qxd8"], 6.95, kind="other"),
            "after_best": None,
            "after_played": _threat(["Qb7+", "Ka4", "Qa6+", "Kb3"], 5.05, kind="infiltrate"),
            "what_best_prevents": None,
            "still_there_after_played": False,
        },
        [],
    )


def tal_rf7() -> dict:
    """Tal–Larsen, Black to play move 18: Rf7 (third line) blunders (eval drops 2.78); Re1 threatens Rxe7. Best Bd8."""
    fen = "rqb2rk1/3nb1pp/p2p4/3P1pP1/1p1B1P2/3B1Q2/PPP4P/2K1R2R b - - 1 18"
    return _sheet(
        _context(fen, viewer="black", phase="middlegame"),
        {
            "multipv": [
                _line(1, "Bd8", "e7d8", 0.19, ["Bd8", "Qh5", "Nc5", "Bxg7", "Nxd3+", "Kb1", "Qc7", "Bxf8"]),
                _line(2, "Re8", "f8e8", -2.05, ["Re8", "Bxg7", "Kxg7", "Qh5", "Bb7", "Re3", "Nf8", "Rhe1"]),
                _line(3, "Rf7", "f8f7", -2.91, ["Rf7", "h4"]),
            ],
            "played": {"san": "Rf7", "uci": "f8f7", "rank": 3, "cp": -259, "mate": None, "score": -2.59,
                       "pv_san": ["Rf7", "h4"], "pv_uci": [],
                       "refutation_san": ["h4", "Nc5", "g6", "hxg6", "h5", "g5", "h6", "g4"]},
            "judgement": _judgement("blunder", "큰 실수", 2.78, 0.19, -2.59, "Bd8", "Rf7", ["Bd8"],
                                    honesty="평가가 2.8점 떨어져 '큰 실수'다. 사실 시트에 있는 근거만 댈 것."),
        },
        {
            "before_my_move": _threat(["Rxe7", "Rf7", "Rxf7", "Kxf7"], 9.61),
            "after_best": None,
            "after_played": _threat(["h4", "Nc5", "g6", "hxg6"], 2.78, kind="other"),
            "what_best_prevents": "Rxe7",
            "still_there_after_played": False,
        },
        [{"square": "e7", "piece": "비숍", "piece_en": "bishop", "color": "black"}],
    )


def tal_qc7_other_side() -> dict:
    """Tal–Larsen, Black to play move 9, viewed by the game's owner (White): Qc7 is a decent move (second line; best Nxd4).

    `mover_is_viewer=False`, so "my"/"the opponent's" flip.
    """
    fen = "r1bq1rk1/pp2bppp/2nppn2/8/3NPP2/2N1BQ2/PPP3PP/2KR1B1R b - - 4 9"
    return _sheet(
        _context(fen, viewer="white", phase="opening"),
        {
            "multipv": [
                _line(1, "Nxd4", "c6d4", -0.87, ["Nxd4", "Bxd4", "e5", "fxe5", "dxe5", "Bxe5", "Qa5", "Bxf6"]),
                _line(2, "Qc7", "d8c7", -1.14, ["Qc7", "Ndb5", "Qb8", "g4", "a6", "Nd4", "Nxd4", "Bxd4"]),
                _line(3, "Bd7", "c8d7", -1.15, ["Bd7", "Rg1"]),
            ],
            "played": {"san": "Qc7", "uci": "d8c7", "rank": 2, "cp": -93, "mate": None, "score": -0.93,
                       "pv_san": ["Qc7", "Ndb5", "Qb8", "g4", "a6", "Nd4", "Nxd4", "Bxd4"], "pv_uci": [],
                       "refutation_san": ["Ndb5", "Qb8", "g4", "a6", "Nd4", "Nxd4", "Bxd4", "b5"]},
            "judgement": _judgement("ok", "괜찮은 수", 0.06, -0.87, -0.93, "Nxd4", "Qc7",
                                    ["Nxd4", "Qc7", "Bd7"],
                                    honesty="둔 수는 최선수 묶음에 든다(엔진 최선수이거나 최선수와 평가가 거의 같다). "
                                            "의미 있는 하락이 없다 — 하락 숫자를 말하지 말고 최선수와 같은 급의 수로 "
                                            "쓸 것. 작은 차이는 엔진 측정 오차다."),
        },
        {
            "before_my_move": _threat(["Kb1", "Bd7", "Nb3", "a5"], 0.68, kind="other"),
            "after_best": None,
            "after_played": _threat(["Ndb5", "Qb8", "g4", "a6"], 0.06, kind="other"),
            "what_best_prevents": None,
            "still_there_after_played": False,
        },
        [],
    )


def italian() -> dict:
    """White to move after 1.e4 e5 2.Nf3 Nc6; Bc4 (3rd line) was played."""
    board = chess.Board()
    for san in ("e4", "e5", "Nf3", "Nc6"):
        board.push_san(san)
    return {
        "context": {"fen": board.fen(), "my_color": "white", "mover_is_viewer": True},
        "engine": {
            "multipv": [
                {"san": "Bb5", "uci": "f1b5", "score": 1.21, "pv_san": ["Bb5", "a6", "Ba4", "Nf6"]},
                {"san": "d4", "uci": "d2d4", "score": 1.1, "pv_san": ["d4", "exd4", "Nxd4"]},
                {"san": "Bc4", "uci": "f1c4", "score": 0.99, "pv_san": ["Bc4", "Bc5"]},
            ],
            "played": {"san": "Bc4", "uci": "f1c4", "refutation_san": ["Nf6", "Ng5"]},
            "judgement": _judgement("mistake", "실수", 1.3, 1.21, -0.09, "Bb5", "Bc4", ["Bb5"]),
        },
        "threats": {"before_my_move": {"moves_san": ["Nxe4"], "gain": 0.5}},
    }


def with_judgement(sheet: dict, **changes) -> dict:
    out = copy.deepcopy(sheet)
    out["engine"]["judgement"].update(changes)
    return out


def composed_sheet(fen: str, *, viewer: str = "white", best: tuple[str, str] | None = None,
                   pv_uci: list[str] | None = None, pv_san: list[str] | None = None,
                   played: tuple[str, str] | None = None) -> dict:
    """Minimal fact sheet for a hand-built position (not a real game). `played` is the played move (SAN, UCI)."""
    lines = []
    if best:
        lines.append({"rank": 1, "san": best[0], "uci": best[1], "cp": 0, "mate": None, "score": 0.0,
                      "pv_san": pv_san or [best[0]], "pv_uci": pv_uci or []})
    mover = "white" if chess.Board(fen).turn else "black"
    engine: dict = {"multipv": lines}
    if played:
        engine["played"] = {"san": played[0], "uci": played[1]}
    return {"context": {"fen": fen, "viewer_color": viewer, "mover_is_viewer": viewer == mover, "side_to_move": mover},
            "engine": engine, "threats": {}}


# Hand-built positions (not real games). White Kb1 Rd1 Pa3, Black Kc8 Nd5 Pb7 — White is 2 points up in material.
ROOK_D1 = "2k5/1p6/8/3n4/8/P7/8/1K1R4 w - - 0 1"
EVEN = "2k5/1p6/8/3n4/8/P7/8/1K1B4 w - - 0 1"            # bishop instead of rook — material is level

QUEEN_A4 = "4k3/pp6/8/8/Q7/8/8/4K3 w - - 0 1"            # W Ke1 Qa4, B Ke8 Pa7 Pb7 — only Qxa7 (b7 out of reach), W +7
ROOK_PAWNS = "4k3/ppp5/8/8/8/8/P7/R3K3 w - - 0 1"        # W Ke1 Ra1 Pa2, B Ke8 Pa7 Pb7 Pc7 — W +3, Black 2 pawns more
PAWN_RACE = "4k3/8/3p4/8/3P4/8/8/4K1N1 w - - 0 1"        # W Ke1 Ng1 Pd4, B Ke8 Pd6 — `d5` is playable for both sides
BISHOP_TAKES = "4k3/8/2N5/1b6/8/8/8/4K3 b - - 0 1"       # Black Bb5 about to take the c6 knight — Black +3 after Bxc6
QUEEN_B5 = "4k3/p7/8/1p6/Q7/8/8/4K3 w - - 0 1"            # W Ke1 Qa4, B Ke8 Pa7 Pb5 — both Qxa7 and Qxb5 are playable


def issue_pairs(result: dict) -> list[tuple[str, str | None]]:
    return [(i["kind"], i["token"]) for i in result["issues"]]


KNIGHT_PAWNS = "4k3/8/8/2b5/8/8/PP6/1N2K3 w - - 0 1"     # W Ke1 Nb1 Pa2 Pb2, B Ke8 Bc5 — White one knight more, W +2
BISHOP_UP = "4k3/8/8/8/8/8/8/2B1K3 w - - 0 1"            # W Ke1 Bc1, B Ke8 — knights level, material W +3


def ok_sheet(fen: str, **kwargs) -> dict:
    sheet = composed_sheet(fen, **kwargs)
    sheet["engine"]["judgement"] = {"label": "ok", "label_text": "괜찮은 수", "drop": 0.1, "near_threshold": False,
                                    "honesty_text": "", "score_before": 0.3, "score_after": 0.2}
    return sheet


def with_eval(before: float, after: float | None = None, fen: str = EVEN, viewer: str = "white") -> dict:
    """`composed_sheet` with an "ok" judgement scored `before` → `after` (the viewer's view)."""
    sheet = composed_sheet(fen, viewer=viewer)
    sheet["engine"]["judgement"] = {"label": "ok", "score_before": before, "score_after": after, "drop": 0.0,
                                    "near_threshold": False, "honesty_text": ""}
    return sheet


PAWNS_ONLY = "4k3/ppp5/2n5/8/8/2N5/8/4K3 w - - 0 1"     # W Ke1 Nc3, B Ke8 Nc6 Pa7 Pb7 Pc7 — pieces level, pawns −3
