"""Pick test-set candidate positions from my blitz and rapid games (`--user` or CHESS_TUTOR_USERNAME; `--opening` narrows).
Stage 1 screens every move shallowly (150k nodes); stage 2 re-checks suspects deeply (800k nodes, MultiPV 3).
Runs `--shard N --shards M` processes by hand (python-chess engines hang in Windows multiprocessing); `--merge` combines.
Output: private/eval/testset_candidates.{json,html} (my FENs and URLs, so private/ and gitignored).
"""
import argparse, json, math, re, sys, time
from pathlib import Path

import chess
import chess.engine
import chess.svg

REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO / "backend"))
from chess_tutor.config import env, load_env, private_root  # noqa: E402

GAMES_DIR = REPO / "data" / "chesscom" / "games"
OUT_DIR = private_root() / "eval"
PIECE_VALUE = {chess.PAWN: 1, chess.KNIGHT: 3, chess.BISHOP: 3, chess.ROOK: 5, chess.QUEEN: 9}
# Key to (ECO name pattern, my colour or None = both); `--opening key:color:regex` replaces it.
ALL_GAMES = {"all": (re.compile(""), None)}
COLORS = {"best": "#15781B", "played": "#C0392B"}
ENGINE = None


def win_chance(cp: float) -> float:
    """Lichess win-chance scale (-1 to 1); cp is White's side."""
    return 2 / (1 + math.exp(-0.00368208 * max(-1000, min(1000, cp)))) - 1


def score_cp(info) -> float:
    return info["score"].white().score(mate_score=1000)


def material(board: chess.Board, color: chess.Color) -> int:
    return sum(PIECE_VALUE[p] * len(board.pieces(p, color)) for p in PIECE_VALUE)


def find_engine() -> Path:
    exe = next((p for p in (REPO / "tools").rglob("stockfish*.exe")), None)
    if not exe:
        sys.exit("No stockfish executable found under tools/.")
    return exe


def init_worker(engine_path: str):
    global ENGINE
    ENGINE = chess.engine.SimpleEngine.popen_uci(engine_path)
    # One thread: more threads make depth shallower for the same nodes (21.2 to 17.1) and results non-reproducible.
    ENGINE.configure({"Threads": 1, "Hash": 256})


def my_names(user: str | None = None) -> frozenset[str]:
    """My lowercase usernames from `--user` or CHESS_TUTOR_USERNAME; exits if neither."""
    load_env()
    raw = user or env("CHESS_TUTOR_USERNAME") or ""
    names = frozenset(n.strip().lower() for n in raw.split(",") if n.strip())
    if not names:
        sys.exit("No username of mine. Put CHESS_TUTOR_USERNAME=<username> in .env"
                 " (pick_positions.py also accepts --user <username>).")
    return names


def parse_opening(spec: str):
    """One `key:color:regex`; the regex matches the ECO name case-insensitively."""
    key, color, pattern = (spec.split(":", 2) + ["", ""])[:3]
    if not key or color not in ("white", "black", "any") or not pattern:
        raise argparse.ArgumentTypeError(f"--opening format is key:white|black|any:regex: {spec!r}")
    try:
        return key, (re.compile(pattern, re.I), None if color == "any" else color)
    except re.error as exc:
        raise argparse.ArgumentTypeError(f"--opening regex error: {exc}") from exc


def load_games(limit_per_opening: int, me: frozenset[str] | None = None, openings: dict | None = None):
    me = me or my_names()
    openings = openings or ALL_GAMES
    games = []
    for f in sorted(GAMES_DIR.glob("*.json")):
        for g in json.loads(f.read_text(encoding="utf-8"))["games"]:
            if g["rules"] != "chess" or g["time_class"] not in ("rapid", "blitz"):
                continue
            if g["white"]["username"].lower() in me:
                color = "white"
            elif g["black"]["username"].lower() in me:
                color = "black"
            else:
                continue
            name = (g.get("eco") or "").rsplit("/", 1)[-1].replace("-", " ")
            for key, (pattern, want_color) in openings.items():
                if want_color in (None, color) and pattern.search(name):
                    games.append({"key": key, "color": color, "url": g["url"], "eco": name,
                                  "end_time": g["end_time"], "pgn": g["pgn"], "tc": g["time_class"]})
    games.sort(key=lambda g: g["end_time"], reverse=True)
    picked, counts = [], {k: 0 for k in openings}
    for g in games:
        if counts[g["key"]] < limit_per_opening:
            counts[g["key"]] += 1
            picked.append(g)
    return picked, counts


def parse_moves(pgn: str):
    body = re.sub(r"\{[^}]*\}|\$\d+|\d+\.(\.\.)?", " ", pgn.split("\n\n", 1)[-1])
    board, boards, moves = chess.Board(), [], []
    for token in body.split():
        if token in ("1-0", "0-1", "1/2-1/2", "*"):
            break
        try:
            move = board.parse_san(token)
        except ValueError:
            break                 # stop at a move that does not parse: later moves would be read on the wrong board
        boards.append(board.copy(stack=False))
        moves.append(move)
        board.push(move)
    boards.append(board.copy(stack=False))
    return boards, moves


def classify(after: chess.Board, played_info, my_color) -> dict:
    """Follows the refutation line to tell a tactical mistake from a quiet one."""
    refutation = played_info["pv"][1:13]
    probe = after.copy()
    start = material(probe, my_color) - material(probe, not my_color)
    diffs = []
    for m in refutation:
        probe.push(m)
        diffs.append((material(probe, my_color) - material(probe, not my_color)) - start)
    mate = played_info["score"].pov(my_color).mate()
    losing = [i for i, d in enumerate(diffs, 1) if d <= -1]
    # Material swings during exchanges, so require the loss to last 4+ plies.
    if mate is not None and mate < 0:
        revealed = 2 * abs(mate)
    elif len(losing) >= 4:
        revealed = losing[0]
    else:
        revealed = None
    first = refutation[0] if refutation else None
    return {"kind": "tactical" if revealed else "quiet", "revealed_depth": revealed,
            "refutation_forcing": bool(first and (after.is_capture(first) or after.gives_check(first))),
            "refutation": [after.variation_san(refutation)] if refutation else []}


def analyse_game(game, screen_nodes, deep_nodes, threshold, screen_margin):
    boards, moves = parse_moves(game["pgn"])
    my_color = chess.WHITE if game["color"] == "white" else chess.BLACK
    sign = 1 if my_color == chess.WHITE else -1
    screen = chess.engine.Limit(nodes=screen_nodes, time=7.0)  # time only caps stalls
    deep = chess.engine.Limit(nodes=deep_nodes, time=7.0)

    evals = [sign * win_chance(score_cp(ENGINE.analyse(b, screen))) if not b.is_game_over() else None
             for b in boards]
    suspects = [ply for ply, before in enumerate(boards[:-1])
                if before.turn == my_color and evals[ply] is not None and evals[ply + 1] is not None
                and evals[ply] - evals[ply + 1] >= threshold - screen_margin and abs(evals[ply]) <= 0.92]

    # Compare best and played on the same position and conditions, so search wobble stays out of the drop.
    out = []
    for ply in suspects:
        before, move = boards[ply], moves[ply]
        top = ENGINE.analyse(before, deep, multipv=3)
        mine = ENGINE.analyse(before, deep, root_moves=[move])  # no multipv, so a dict, not a list
        wc_best = sign * win_chance(score_cp(top[0]))
        drop = wc_best - sign * win_chance(score_cp(mine))
        if drop < threshold or abs(wc_best) > 0.9:  # decided positions are not judged
            continue
        ok_moves = [before.san(i["pv"][0]) for i in top
                    if sign * win_chance(score_cp(i)) >= wc_best - threshold]
        majors_minors = sum(len(before.pieces(p, c)) for p in (chess.KNIGHT, chess.BISHOP, chess.ROOK, chess.QUEEN)
                            for c in (chess.WHITE, chess.BLACK))
        out.append({
            "opening": game["key"], "url": game["url"], "time_class": game["tc"], "eco": game["eco"],
            "ply": ply, "my_color": game["color"], "fen": before.fen(),
            "phase": "endgame" if majors_minors <= 6 else "middlegame" if majors_minors <= 10 or ply > 24 else "opening",
            "played": before.san(move), "best": before.san(top[0]["pv"][0]),
            "best_pv": [before.variation_san(top[0]["pv"][:6])],
            "wc_before": round(wc_best, 3), "drop": round(drop, 3),
            "label": "blunder" if drop >= 0.3 else "mistake" if drop >= 0.2 else "inaccuracy",
            "width_ok_moves": len(ok_moves), "ok_moves": ok_moves,
            **classify(boards[ply + 1], mine, my_color),
        })
    return len(suspects), out


def render_html(candidates, path: Path, per_opening: int):
    parts = ['<meta charset="utf-8"><style>body{font-family:sans-serif;max-width:1100px;margin:auto}'
             'figure{display:inline-block;margin:6px 14px 18px 0;vertical-align:top}'
             'figcaption{font-size:13px;max-width:320px}</style><h2>Test-set candidates</h2>'
             '<p>Green = best move, red = the move I played. Pick 20 from below.</p>']
    for key in dict.fromkeys(c["opening"] for c in candidates):
        rows = [c for c in candidates if c["opening"] == key][:per_opening]
        parts.append(f"<h3>{key} ({len(rows)})</h3>")
        for c in rows:
            board = chess.Board(c["fen"])
            played, best = board.parse_san(c["played"]), board.parse_san(c["best"])
            arrows = [chess.svg.Arrow(best.from_square, best.to_square, color=COLORS["best"] + "cc")]
            if played != best:
                arrows.append(chess.svg.Arrow(played.from_square, played.to_square, color=COLORS["played"] + "cc"))
            svg = chess.svg.board(board, arrows=arrows, size=320, orientation=(c["my_color"] == "white"))
            lichess = "https://lichess.org/analysis/standard/" + c["fen"].replace(" ", "_") + f"?color={c['my_color']}"
            parts.append(
                f'<figure>{svg}<figcaption><b>{c["played"]}</b> → {c["best"]} · {c["label"]} '
                f'(drop {c["drop"]}) · {"tactical" if c["kind"] == "tactical" else "quiet mistake"}'
                f'{"(" + str(c["revealed_depth"]) + " moves later)" if c["revealed_depth"] else ""}<br>'
                f'{c["width_ok_moves"]} decent moves · {c["phase"]} ply {c["ply"]} · {c["time_class"]}<br>'
                f'<a href="{lichess}">Lichess</a> · <a href="{c["url"]}">game</a></figcaption></figure>')
    path.write_text("".join(parts), encoding="utf-8")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--user", help="my username(s), comma-separated. Default: the environment variable CHESS_TUTOR_USERNAME")
    ap.add_argument("--opening", action="append", type=parse_opening, metavar="KEY:COLOR:REGEX",
                    help="target opening (may be given several times). COLOR is white|black|any. Default: all")
    ap.add_argument("--games", type=int, default=30, help="recent games per --opening (from all games without --opening)")
    ap.add_argument("--screen-nodes", type=int, default=150_000, help="nodes for stage 1 screening")
    ap.add_argument("--deep-nodes", type=int, default=800_000, help="nodes for stage 2 confirmation")
    ap.add_argument("--shard", type=int, default=0, help="the shard number this process handles")
    ap.add_argument("--shards", type=int, default=1, help="total number of shards (launch that many scripts)")
    ap.add_argument("--merge", action="store_true", help="merge shard results into JSON and HTML")
    ap.add_argument("--drop", type=float, default=0.1, help="win-chance drop threshold")
    ap.add_argument("--screen-margin", type=float, default=0.04, help="lower the threshold by this much in screening")
    ap.add_argument("--show", type=int, default=40, help="how many to show per opening in the HTML")
    args = ap.parse_args()

    OUT_DIR.mkdir(parents=True, exist_ok=True)
    if args.merge:
        merged = [c for f in sorted(OUT_DIR.glob("testset_candidates.shard*.json"))
                  for c in json.loads(f.read_text(encoding="utf-8"))]
        ordered = sorted(merged, key=lambda c: (c["opening"], c["kind"] != "quiet", -c["drop"]))
        (OUT_DIR / "testset_candidates.json").write_text(
            json.dumps(ordered, ensure_ascii=False, indent=1), encoding="utf-8")
        render_html(ordered, OUT_DIR / "testset_candidates.html", args.show)
        kinds = {k: sum(c["kind"] == k for c in ordered) for k in ("quiet", "tactical")}
        print(f"{len(ordered)} candidates (quiet mistakes {kinds['quiet']}, tactical {kinds['tactical']}) → {OUT_DIR}")
        return

    me = my_names(args.user)
    engine_path = find_engine()
    games, counts = load_games(args.games, me, dict(args.opening or ALL_GAMES))
    mine = games[args.shard::args.shards]
    print(f"[shard {args.shard}/{args.shards}] games {len(mine)}/{len(games)} {counts} · "
          f"screening {args.screen_nodes:,} nodes → confirming {args.deep_nodes:,} nodes", flush=True)

    init_worker(str(engine_path))
    out_path = OUT_DIR / f"testset_candidates.shard{args.shard}.json"
    candidates, started = [], time.time()
    try:
        for i, game in enumerate(mine, 1):
            suspects, found = analyse_game(game, args.screen_nodes, args.deep_nodes, args.drop, args.screen_margin)
            candidates += found
            out_path.write_text(json.dumps(candidates, ensure_ascii=False, indent=1), encoding="utf-8")
            elapsed = time.time() - started
            print(f"  [{args.shard}] [{i}/{len(mine)}] {game['key']:9} {game['tc']:6} {suspects:2} suspects → {len(found):2} candidates "
                  f"({elapsed/60:.1f} min elapsed, about {elapsed/i*(len(mine)-i)/60:.1f} min left)", flush=True)
    finally:
        ENGINE.quit()
    print(f"[shard {args.shard}] done: {len(candidates)} candidates → {out_path.name}", flush=True)


if __name__ == "__main__":
    main()
