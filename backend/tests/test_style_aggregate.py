"""Playstyle report aggregation: scope, class separation, verdicts, change rules, opening thresholds, highlight order.

Inputs are hand-made feature dicts (not through `extract_game`); numbers are chosen to cross the rules' boundaries.
"""
from __future__ import annotations

import copy
import unittest

from chess_tutor.style import aggregate as A
from chess_tutor.style import rules
from chess_tutor.style.extract import EVENT_KINDS, PHASES, STYLE_FEATURES_VERSION, SUBTYPES


def side(moves: int = 30, **counters) -> dict:
    out = {"moves": moves, "clock_moves": moves, "hang": 0, "material_loss": 0, "missed_capture": 0,
           "mate1_chances": 0, "missed_mate1": 0, "allowed_mate1": 0, "tt": None,
           "castle": {"ply": 9, "side": "K"}, "opening_clock_share": 0.2,
           "hang_subtypes": dict.fromkeys(SUBTYPES, 0), "material_loss_subtypes": dict.fromkeys(SUBTYPES, 0),
           "missed_capture_decided": 0, "kingside_push": None, "open_center": None,
           "seconds": {phase: [1.0] for phase in PHASES}, "events": {kind: [] for kind in EVENT_KINDS}}
    out.update(counters)
    for kind in EVENT_KINDS:
        if kind in counters and isinstance(counters[kind], int):
            out["events"][kind] = [{"ply": 10 + 2 * i, "fen_before": "8/8/8/8/8/8/8/K6k w - - 0 1",
                                    "played_uci": "a1a2", "better_uci": None} for i in range(counters[kind])]
    return out


def features(*, result: str = "win", termination: str = "resign", color: str = "white", me: dict | None = None,
             opp: dict | None = None, family: str | None = None, my_rating: int = 800, opp_rating: int = 800,
             lead: int | None = None, deficit: int | None = None, standard: bool = True, plies: int = 60) -> dict:
    return {"version": STYLE_FEATURES_VERSION, "my_color": color, "standard": standard, "plies": plies,
            "time_control": "60+1", "base": 60, "inc": 1, "result": result, "termination": termination,
            "my_rating": my_rating, "opp_rating": opp_rating, "end_phase": "endgame", "final_balance": 0,
            "lead_index": lead, "deficit_index": deficit,
            "book": {"plies": 4, "left_by": "me", "eco": None, "name": family, "family": family},
            "sides": {"me": me or side(), "opp": opp or side()}}


def record(i: int, f: dict, *, time_class: str = "bullet", rated: int = 1) -> dict:
    return {"game_id": f"g{time_class}{i:05d}", "end_time": 1_000_000 + i, "time_class": time_class,
            "rated": rated, "features": f}


def many(n: int, make, *, start: int = 0, time_class: str = "bullet", rated: int = 1) -> list[dict]:
    return [record(start + i, make(i), time_class=time_class, rated=rated) for i in range(n)]


def by_key(rows: list[dict]) -> dict:
    return {row["key"]: row for row in rows}


class ScopeTest(unittest.TestCase):
    def test_unrated_daily_and_broken_rows_are_excluded(self) -> None:
        good = record(1, features())
        self.assertTrue(A.eligible(good))
        self.assertFalse(A.eligible(dict(good, rated=0)))
        self.assertFalse(A.eligible(dict(good, time_class="daily")))
        self.assertFalse(A.eligible(record(2, features(standard=False))))
        self.assertFalse(A.eligible(record(3, {"version": 1, "my_color": "white", "error": "ValueError"})))
        unfinished = features()
        unfinished["result"] = None
        self.assertFalse(A.eligible(record(4, unfinished)))

    def test_available_classes_count_only_eligible_games(self) -> None:
        recs = (many(150, lambda i: features())
                + many(149, lambda i: features(), time_class="blitz")
                + many(40, lambda i: features(), start=500, time_class="blitz", rated=0)
                + many(200, lambda i: features(), time_class="daily"))
        self.assertEqual(A.available_classes(recs), [
            {"time_class": "bullet", "games": 150, "available": True},
            {"time_class": "blitz", "games": 149, "available": False},
            {"time_class": "rapid", "games": 0, "available": False},
        ])
        blitz = A.build_report(recs, "blitz")
        self.assertFalse(blitz["available"])
        self.assertEqual((blitz["overview"], blitz["metrics"], blitz["changes"]), (None, [], []))
        with self.assertRaises(ValueError):
            A.build_report(recs, "daily")

    def test_time_classes_are_never_pooled(self) -> None:
        bullet = many(200, lambda i: features(result="loss", termination="timeout"))
        rapid = many(200, lambda i: features(result="win"), time_class="rapid")
        rep = A.build_report(bullet + rapid, "bullet")
        self.assertEqual(rep["overview"]["games"], 200)
        self.assertEqual(rep["overview"]["score"], 0.0)
        self.assertEqual(by_key(rep["metrics"])["timeout_loss"]["value"], 1.0)
        self.assertEqual(A.build_report(bullet + rapid, "rapid")["overview"]["score"], 1.0)


class MetricTest(unittest.TestCase):
    def test_opponent_baseline_and_verdict(self) -> None:
        # Per 30-move game I alternate 1 and 2 (5/100 moves), the opponent 0 and 1 (1.67/100): 200% apart, z ≈ 20
        # → weakness.
        recs = many(200, lambda i: features(me=side(hang=2 if i % 2 else 1), opp=side(hang=1 if i % 2 else 0)))
        rows = by_key(A.build_report(recs, "bullet")["metrics"])
        hang = rows["hang_episodes"]
        self.assertEqual((hang["value"], hang["opp"]["value"]), (5.0, 1.667))
        self.assertEqual((hang["unit"], hang["family"], hang["events"], hang["n"]), ("per100", "tactics", 300, 6000))
        self.assertEqual(hang["verdict"], "weakness")
        self.assertTrue(hang["has_examples"])
        self.assertFalse(rows["missed_capture"]["has_examples"])        # no events of mine
        self.assertEqual(rows["missed_capture"]["verdict"], "neutral")

    def test_unavoidable_counts_are_detail_not_rate(self) -> None:
        recs = many(200, lambda i: features(me=side(hang=1, hang_unavoidable=2, allowed_mate1_forced=1),
                                            opp=side(material_loss_unavoidable=3)))
        rows = by_key(A.build_report(recs, "bullet")["metrics"])
        self.assertEqual((rows["hang_episodes"]["value"], rows["hang_episodes"]["detail"]["unavoidable"]),
                         (round(100 / 30, 3), 400))
        self.assertEqual(rows["allowed_mate1"]["detail"], {"unavoidable": 200})
        self.assertEqual(rows["material_loss"]["opp"]["detail"]["unavoidable"], 600)
        self.assertEqual(rows["material_loss"]["opp"]["value"], 0.0)
        self.assertEqual(rows["missed_capture"]["detail"], {"decided": 0})

    def test_small_relative_gap_is_neutral_even_with_a_big_z(self) -> None:
        # Time trouble over 2,000 games: me 40%, opponent 33.4% → z ≈ 4.4 but the relative gap is 20% < 25%.
        recs = many(2000, lambda i: features(
            me=side(tt={"ply": 50, "balance": 0} if i % 5 < 2 else None),
            opp=side(tt={"ply": 51, "balance": 0} if i % 3 == 0 else None)))
        tt = by_key(A.build_report(recs, "bullet")["metrics"])["time_trouble"]
        self.assertGreater(tt["gap_z"], rules.VERDICT_Z)
        self.assertLess(tt["rel"], rules.VERDICT_REL)
        self.assertEqual(tt["verdict"], "neutral")

    def test_good_metric_direction_and_conversion_views(self) -> None:
        # 90 wins in 100 games where I held +3; the opponent won 50 of 100 games where they held +3.
        recs = (many(100, lambda i: features(lead=10, result="win" if i < 90 else "loss",
                                             termination="timeout" if i >= 90 else "resign"))
                + many(100, lambda i: features(deficit=10, result="loss" if i < 50 else "win"), start=100))
        rows = by_key(A.build_report(recs, "bullet")["metrics"])
        conv = rows["conversion"]
        self.assertEqual((conv["value"], conv["n"], conv["opp"]["value"], conv["opp"]["n"]), (0.9, 100, 0.5, 100))
        self.assertEqual(conv["verdict"], "strength")
        self.assertEqual((rows["comeback"]["value"], rows["comeback"]["opp"]["value"]), (0.5, 0.1))
        self.assertEqual(rows["conversion_leaks"]["value"], {"timeout": 10})
        self.assertEqual(rows["conversion_leaks"]["unit"], "count")
        self.assertEqual(rows["conversion_leaks"]["verdict"], "neutral")

    def test_time_trouble_scores_and_not_behind(self) -> None:
        recs = many(200, lambda i: features(
            result="win" if i % 2 else "loss",
            me=side(tt={"ply": 40, "balance": -3 if i % 4 == 0 else 1} if i < 100 else None)))
        rows = by_key(A.build_report(recs, "bullet")["metrics"])
        self.assertEqual((rows["score_in_tt"]["value"], rows["score_in_tt"]["n"]), (0.5, 100))
        # The 25 games that went to −3 are all i % 4 == 0 (even = loss) → 50 wins in the other 75.
        self.assertEqual((rows["score_in_tt_not_behind"]["n"], rows["score_in_tt_not_behind"]["value"]),
                         (75, round(50 / 75, 4)))

    def test_missed_mate_is_a_share_of_chances(self) -> None:
        recs = many(200, lambda i: features(me=side(mate1_chances=2, missed_mate1=1 if i % 2 else 0)))
        mm = by_key(A.build_report(recs, "bullet")["metrics"])["missed_mate1"]
        self.assertEqual((mm["value"], mm["n"], mm["events"]), (0.25, 400, 100))

    def test_castling_only_counts_long_games(self) -> None:
        recs = (many(150, lambda i: features(me=side(castle={"ply": 19, "side": "Q"} if i % 3 else None)))
                + many(50, lambda i: features(plies=20, me=side(castle=None)), start=150))
        castled = by_key(A.build_report(recs, "bullet")["metrics"])["castled"]
        self.assertEqual((castled["n"], castled["value"]), (150, round(100 / 150, 4)))
        self.assertEqual(castled["detail"], {"kingside": 0.0, "median_move": 10})

    def test_every_metric_has_the_contract_shape(self) -> None:
        rows = A.build_report(many(150, lambda i: features()), "bullet")["metrics"]
        self.assertEqual([r["key"] for r in rows], list(A.METRIC_KEYS))
        for r in rows:
            self.assertLessEqual({"key", "family", "unit", "value", "ci", "n", "events", "opp", "gap_z", "verdict",
                                  "has_examples"}, set(r))
            self.assertIn(r["family"], ("time", "tactics", "conversion", "habits"))
            self.assertIn(r["unit"], ("share", "per100", "score", "seconds", "count"))
            self.assertIn(r["verdict"], ("strength", "weakness", "neutral"))
        seconds = by_key(rows)["seconds_by_phase"]
        self.assertEqual(seconds["value"], {"opening": 1.0, "middlegame": 1.0, "endgame": 1.0})


def subtype_counts(moved: int = 0, ignored: int = 0, other: int = 0) -> dict:
    return {"moved_into_attack": moved, "ignored_threat": ignored, "other": other}


class V3MetricTest(unittest.TestCase):
    """Subtype shares, missed captures in decided games, two habits (verdict vs the opponent's rate, results as an
    aside)."""

    def test_subtype_shares_with_ci_only_when_n_allows(self) -> None:
        recs = many(200, lambda i: features(
            me=side(hang=1, hang_subtypes=subtype_counts(moved=1) if i % 2 else subtype_counts(ignored=1),
                    material_loss_subtypes=subtype_counts(other=1) if i < 10 else subtype_counts()),
            opp=side(hang_subtypes=subtype_counts(moved=3))))
        rows = by_key(A.build_report(recs, "bullet")["metrics"])
        hang = rows["hang_episodes"]["detail"]["subtypes"]
        self.assertEqual((hang["n"], hang["moved_into_attack"]["k"], hang["moved_into_attack"]["share"]),
                         (200, 100, 0.5))
        self.assertEqual(hang["ignored_threat"]["share"], 0.5)
        self.assertEqual(hang["other"], {"k": 0, "share": 0.0, "ci": [0.0, 0.019]})
        lo, hi = hang["moved_into_attack"]["ci"]
        self.assertLess(lo, 0.5)
        self.assertGreater(hi, 0.5)
        self.assertEqual(rows["hang_episodes"]["opp"]["detail"]["subtypes"]["moved_into_attack"]["share"], 1.0)
        # 10 events < SUBTYPE_MIN_N (20): the share is included, the interval is not.
        loss = rows["material_loss"]["detail"]["subtypes"]
        self.assertEqual((loss["n"], loss["other"]["share"], loss["other"]["ci"]), (10, 1.0, None))
        # No events, no share.
        none = A.side_metric("material_loss", A.class_games(recs, "bullet"), "opp")["detail"]["subtypes"]
        self.assertEqual((none["n"], none["other"]), (0, {"k": 0, "share": None, "ci": None}))

    def test_decided_missed_captures_are_detail_not_rate(self) -> None:
        recs = many(200, lambda i: features(me=side(missed_capture=1, missed_capture_decided=2),
                                            opp=side(missed_capture_decided=1)))
        mc = by_key(A.build_report(recs, "bullet")["metrics"])["missed_capture"]
        self.assertEqual((mc["value"], mc["detail"], mc["opp"]["detail"]), (round(100 / 30, 3), {"decided": 400},
                                                                           {"decided": 200}))

    def test_kingside_push_share_verdict_and_outcome(self) -> None:
        # Me: pushed in 50/200 games and lost them all (expected 0.5 → −0.5), won all the rest (+0.5).
        # Opponent: pushed in 100/200 games → my rate 25% vs 50%: strength (fewer bad habits). Results do not
        # decide the verdict.
        recs = many(200, lambda i: features(
            result="loss" if i % 4 == 0 else "win",
            me=side(kingside_push={"flag": i % 4 == 0, "ply": 21 if i % 4 == 0 else None}),
            opp=side(kingside_push={"flag": i % 2 == 0, "ply": 22 if i % 2 == 0 else None})))
        row = by_key(A.build_report(recs, "bullet")["metrics"])["kingside_pawn_push_after_castle"]
        self.assertEqual((row["family"], row["unit"], row["value"], row["n"], row["events"]),
                         ("habits", "share", 0.25, 200, 50))
        self.assertEqual((row["opp"]["value"], row["verdict"]), (0.5, "strength"))
        outcome = row["detail"]["outcome"]
        self.assertEqual((outcome["flagged"], outcome["unflagged"]), ({"n": 50, "mean": -0.5}, {"n": 150, "mean": 0.5}))
        self.assertEqual((outcome["diff"], outcome["ci"]), (-1.0, [-1.0, -1.0]))
        # Opponent: of 100 games with the push they won half (+0.5) and lost half (−0.5) → mean 0; they lost every
        # game without it → +0.5 difference.
        self.assertEqual(row["opp"]["detail"]["outcome"]["diff"], 0.5)
        self.assertTrue(row["has_examples"])              # games with the push exist (kind kingside_pawn_push)

    def test_unmeasured_games_are_left_out_and_small_groups_give_no_diff(self) -> None:
        recs = many(200, lambda i: features(
            me=side(kingside_push=None if i >= 30 else {"flag": i < 10, "ply": None})))
        row = by_key(A.build_report(recs, "bullet")["metrics"])["kingside_pawn_push_after_castle"]
        self.assertEqual((row["n"], row["events"], row["value"]), (30, 10, round(10 / 30, 4)))
        self.assertEqual(row["detail"]["outcome"]["flagged"]["n"], 10)
        self.assertEqual((row["detail"]["outcome"]["diff"], row["detail"]["outcome"]["ci"]), (None, None))   # 10 < 20
        self.assertEqual(row["opp"]["value"], None)
        self.assertEqual(row["verdict"], "neutral")

    def test_uncastled_open_center_share_and_material_loss_rate(self) -> None:
        # 190 games measured. 19 of the 38 flagged games lost material (50%), 19 of the other 152 (12.5%). Every game
        # is flagged for the opponent.
        def make(i: int) -> dict:
            mine = None if i >= 190 else {"flag": i % 5 == 0, "loss": i % 10 in (0, 1)}
            return features(me=side(open_center=mine), opp=side(open_center={"flag": True, "loss": False}))
        row = by_key(A.build_report(many(200, make), "bullet")["metrics"])["uncastled_open_center"]
        self.assertEqual((row["value"], row["n"], row["events"], row["opp"]["value"]), (0.2, 190, 38, 1.0))
        self.assertEqual(row["verdict"], "strength")
        loss = row["detail"]["loss"]
        self.assertEqual((loss["flagged"], loss["unflagged"]), ({"n": 38, "mean": 0.5}, {"n": 152, "mean": 0.125}))
        self.assertEqual(loss["diff"], 0.375)
        self.assertLess(loss["ci"][0], 0.375)
        self.assertEqual(row["opp"]["detail"]["loss"]["diff"], None)                # zero unflagged games

    def test_habit_weakness_when_the_owner_does_it_more(self) -> None:
        recs = many(300, lambda i: features(me=side(open_center={"flag": i % 2 == 0, "loss": False}),
                                            opp=side(open_center={"flag": i % 5 == 0, "loss": False})))
        self.assertEqual(by_key(A.build_report(recs, "bullet")["metrics"])["uncastled_open_center"]["verdict"],
                         "weakness")


class PeriodTest(unittest.TestCase):
    def test_windows_are_anchored_at_the_newest_game(self) -> None:
        games = list(range(700))
        sizes = [len(w) for w in A.windows(games, 300)]
        self.assertEqual(sizes, [400, 300])                        # remainder 100 < 150 → joins the next window
        self.assertEqual(A.windows(games, 300)[-1], list(range(400, 700)))
        self.assertEqual([len(w) for w in A.windows(list(range(620)), 300)], [320, 300])   # 20 < 150 → joins
        self.assertEqual([len(w) for w in A.windows(list(range(450)), 300)], [150, 300])   # 150 ≥ 150 → own window
        self.assertEqual(A.windows([], 300), [])

    def test_period_rows(self) -> None:
        recs = many(450, lambda i: features(my_rating=700 + i, me=side(hang=1)))
        periods = A.build_report(recs, "bullet")["periods"]
        self.assertEqual([p["n"] for p in periods], [150, 300])
        self.assertEqual(periods[-1]["from"], 1_000_150)
        self.assertEqual(periods[-1]["to"], 1_000_449)
        self.assertEqual(periods[-1]["median_rating"], 999.5)
        self.assertEqual(periods[-1]["metrics"]["hang_episodes"]["value"], round(100 / 30, 3))
        self.assertEqual(set(periods[0]["metrics"]), set(A.PERIOD_KEYS))


def timeout_games(earlier: int, earlier_rate: float, latest: int, latest_rate: float) -> list[dict]:
    """`earlier` games, then `latest` games. Only the loss-on-time rate differs (other metrics stay the same)."""
    def make(n: int, rate: float, offset: int) -> list[dict]:
        losses = round(n * rate)
        return many(n, lambda i: features(result="loss" if i < losses else "win",
                                          termination="timeout" if i < losses else "resign"), start=offset)
    return make(earlier, earlier_rate, 0) + make(latest, latest_rate, earlier)


class ChangeRuleTest(unittest.TestCase):
    def change(self, recs: list[dict], key: str) -> dict | None:
        return by_key(A.change_rows(A.class_games(recs, "bullet"), 150)).get(key)

    def test_fixed_habit_is_a_finding(self) -> None:
        # 30% → 10%: z = −4.73, relative change −67%, latest window 150 games ≥ 50 → finding, improved (habit fixed).
        c = self.change(timeout_games(300, 0.30, 150, 0.10), "timeout_loss")
        self.assertEqual((c["level"], c["kind"], c["before"], c["after"]), ("finding", "improved", 0.3, 0.1))
        self.assertLess(c["z"], -rules.CHANGE_Z_FINDING)
        self.assertEqual((c["n_before"], c["n_after"]), (300, 150))

    def test_new_bad_habit_is_a_worsened_finding(self) -> None:
        c = self.change(timeout_games(300, 0.30, 150, 0.50), "timeout_loss")
        self.assertEqual((c["level"], c["kind"]), ("finding", "worsened"))

    def test_watch_and_none(self) -> None:
        # 30% → 20%: z = −0.1/0.04422 = −2.26(1.96 ≤ |z| < 2.58, relative change −33%) → watch.
        # 30% → 22%: z = −1.80 → not included.
        c = self.change(timeout_games(300, 0.30, 150, 0.20), "timeout_loss")
        self.assertEqual(c["level"], "watch")
        self.assertAlmostEqual(c["z"], -2.26, places=2)
        self.assertIsNone(self.change(timeout_games(300, 0.30, 150, 0.22), "timeout_loss"))

    def test_rates_need_enough_events_in_the_latest_window(self) -> None:
        def build(latest_counts) -> list[dict]:
            earlier = many(300, lambda i: features(me=side(hang=i % 4)))              # 5/100 moves
            latest = many(150, lambda i: features(me=side(hang=latest_counts(i))), start=300)
            return earlier + latest
        few = self.change(build(lambda i: 1 if i < 10 else 0), "hang_episodes")    # 10 events < 20
        self.assertEqual((few["level"], few["kind"], few["events_after"]), ("watch", "improved", 10))
        self.assertLess(few["z"], -rules.CHANGE_Z_FINDING)
        enough = self.change(build(lambda i: i % 2), "hang_episodes")              # 75 events
        self.assertEqual(enough["level"], "finding")

    def test_good_metric_direction_flips_and_gaps_are_reported(self) -> None:
        def make(n: int, rate: float, offset: int) -> list[dict]:
            castles = round(n * rate)
            return many(n, lambda i: features(me=side(castle={"ply": 9, "side": "K"} if i < castles else None),
                                              opp=side(castle=None)), start=offset)
        c = self.change(make(300, 0.6, 0) + make(150, 0.9, 300), "castled")
        self.assertEqual((c["kind"], c["level"]), ("improved", "finding"))
        self.assertEqual((c["gap_before"], c["gap_after"]), (0.6, 0.9))

    def test_needs_a_full_earlier_window(self) -> None:
        self.assertEqual(A.change_rows(A.class_games(timeout_games(140, 0.3, 150, 0.0), "bullet"), 150), [])


class OpeningTest(unittest.TestCase):
    def test_thresholds_and_ranking(self) -> None:
        recs = (many(29, lambda i: features(family="Tiny"))
                + many(30, lambda i: features(family="Shown", result="win" if i < 18 else "loss"), start=100)
                + many(100, lambda i: features(family="Big", result="win" if i < 50 else "loss"), start=200)
                + many(40, lambda i: features(family="Clear", result="win"), start=400)
                + many(50, lambda i: features(color="black", family="Black side"), start=500))
        rep = A.build_report(recs, "bullet")
        white = {r["family"]: r for r in rep["openings"]["white"]}
        self.assertNotIn("Tiny", white)                               # n = 29 < 30
        self.assertEqual(set(white), {"Shown", "Big", "Clear"})
        self.assertEqual([r["family"] for r in rep["openings"]["white"]], ["Clear", "Shown", "Big"])   # by diff
        self.assertFalse(white["Shown"]["claim"])     # n = 30, 0.60 [0.42–0.75] contains the overall 0.69 (137/199)
        self.assertTrue(white["Big"]["claim"])        # n = 100
        self.assertTrue(white["Clear"]["claim"])      # 40 wins in 40 [0.91–1.0] excludes the overall score
        self.assertEqual((white["Big"]["score"], white["Big"]["expected"], white["Big"]["diff"]), (0.5, 0.5, 0.0))
        self.assertEqual([r["family"] for r in rep["openings"]["black"]], ["Black side"])


def metric(key: str, verdict: str, rel: float | None, family: str = "tactics") -> dict:
    return {"key": key, "family": family, "verdict": verdict, "rel": rel, "value": 1.0, "opp": {"value": 0.5}}


class HighlightTest(unittest.TestCase):
    def test_order_and_caps(self) -> None:
        rows = [
            metric("hang_episodes", "weakness", 0.40),
            metric("time_trouble", "weakness", 0.401, family="time"),   # equal to 2 decimals → time management first
            metric("missed_capture", "weakness", 0.90),
            metric("allowed_mate1", "weakness", 0.30),
            metric("conversion", "strength", 0.30, family="conversion"),
            metric("castled", "strength", None, family="habits"),          # no relative gap (opponent 0) → largest effect
            metric("comeback", "strength", -0.50, family="conversion"),
            metric("material_loss", "neutral", 5.0),
        ]
        picked = A.highlight_rows(rows)
        self.assertEqual([(h["key"], h["verdict"]) for h in picked], [
            ("missed_capture", "weakness"), ("time_trouble", "weakness"), ("hang_episodes", "weakness"),
            ("castled", "strength"), ("comeback", "strength"), ("conversion", "strength"),
        ])
        self.assertEqual(set(picked[0]), {"key", "verdict", "value", "opp_value"})

    def test_one_card_per_theme_keeps_the_larger_effect(self) -> None:
        rows = [
            metric("score_in_tt", "strength", 0.37, family="time"),
            metric("score_in_tt_not_behind", "strength", 0.39, family="time"),
            metric("material_loss", "weakness", 0.50),
            metric("hang_episodes", "weakness", 0.30),
            metric("castled", "strength", 0.30, family="habits"),
        ]
        picked = A.highlight_rows(rows)
        self.assertEqual([(h["key"], h["verdict"]) for h in picked], [
            ("material_loss", "weakness"), ("score_in_tt_not_behind", "strength"), ("castled", "strength"),
        ])

    def test_castling_habits_share_a_theme_but_the_pawn_push_does_not(self) -> None:
        rows = [metric("castled", "strength", 0.30, family="habits"),
                metric("uncastled_open_center", "strength", -0.46, family="habits"),
                metric("kingside_pawn_push_after_castle", "strength", -0.35, family="habits")]
        self.assertEqual([h["key"] for h in A.highlight_rows(rows)],
                         ["uncastled_open_center", "kingside_pawn_push_after_castle"])

    def test_theme_dedupe_is_per_verdict_side(self) -> None:
        rows = [metric("hang_episodes", "strength", -0.40), metric("material_loss", "weakness", 0.50)]
        self.assertEqual([(h["key"], h["verdict"]) for h in A.highlight_rows(rows)],
                         [("material_loss", "weakness"), ("hang_episodes", "strength")])

    def test_theme_dedupe_still_fills_up_to_the_cap(self) -> None:
        rows = [metric("score_in_tt", "strength", 0.9, family="time"),
                metric("score_in_tt_not_behind", "strength", 0.8, family="time"),
                metric("conversion", "strength", 0.7, family="conversion"),
                metric("comeback", "strength", 0.6, family="conversion"),
                metric("castled", "strength", 0.5, family="habits")]
        self.assertEqual([h["key"] for h in A.highlight_rows(rows)], ["score_in_tt", "conversion", "comeback"])

    def test_report_highlights_come_from_non_neutral_metrics(self) -> None:
        recs = many(200, lambda i: features(me=side(hang=2 if i % 2 else 1), opp=side(hang=1 if i % 2 else 0)))
        rep = A.build_report(recs, "bullet")
        self.assertEqual(rep["highlights"], [{"key": "hang_episodes", "verdict": "weakness", "value": 5.0,
                                              "opp_value": 1.667}])


class LossCauseTest(unittest.TestCase):
    def test_counts_and_shares_by_termination_for_both_sides(self) -> None:
        def make(i: int) -> dict:
            if i < 60:
                return features(result="loss", termination="timeout")
            if i < 80:
                return features(result="loss", termination="checkmate")
            if i < 100:
                return features(result="loss", termination="resign")
            if i < 110:
                return features(result="draw", termination="draw_repetition")
            if i < 170:
                return features(result="win", termination="resign")
            return features(result="win", termination="timeout")
        rep = A.build_report(many(200, make), "bullet")
        causes = rep["loss_causes"]
        self.assertEqual((causes["me"]["games"], causes["me"]["losses"]), (200, 100))
        self.assertEqual(causes["me"]["by"], [
            {"termination": "timeout", "count": 60, "share": 0.6},
            {"termination": "checkmate", "count": 20, "share": 0.2},
            {"termination": "resign", "count": 20, "share": 0.2},
        ])
        self.assertEqual(causes["opp"]["losses"], 90)                        # the 10 draws are not losses
        self.assertEqual([(r["termination"], r["count"]) for r in causes["opp"]["by"]], [("resign", 60), ("timeout", 30)])

    def test_same_scope_as_the_report(self) -> None:
        recs = many(150, lambda i: features(result="loss", termination="timeout"))
        recs += many(40, lambda i: features(result="loss", termination="resign"), start=500, rated=0)
        recs += many(40, lambda i: features(result="loss", termination="checkmate"), start=600, time_class="blitz")
        causes = A.build_report(recs, "bullet")["loss_causes"]
        self.assertEqual(causes["me"]["by"], [{"termination": "timeout", "count": 150, "share": 1.0}])
        self.assertEqual(causes["opp"], {"games": 150, "losses": 0, "by": []})

    def test_unavailable_class_has_no_loss_causes(self) -> None:
        self.assertIsNone(A.build_report(many(20, lambda i: features()), "bullet")["loss_causes"])


class ExampleTest(unittest.TestCase):
    def test_newest_first_owner_only_and_limited(self) -> None:
        recs = many(200, lambda i: features(me=side(hang=2), opp=side(hang=5)))
        rows = A.example_rows(recs, "bullet", "hang", limit=5)
        self.assertEqual([(r["game_id"], r["ply"]) for r in rows],
                         [("gbullet00199", 10), ("gbullet00199", 12), ("gbullet00198", 10), ("gbullet00198", 12),
                          ("gbullet00197", 10)])
        self.assertEqual(set(rows[0]), {"game_id", "ply", "end_time", "fen_before", "played_uci", "better_uci",
                                        "my_color", "opp_rating", "lost_square", "attacker_square"})
        latest = A.example_rows(recs, "bullet", "hang", scope="latest", limit=1000)
        self.assertEqual(len(latest), 400)            # 200 games < latest window of 300 → all, 2 per game
        self.assertEqual(A.example_rows(recs, "blitz", "hang"), [])

    def test_unavailable_class_gives_no_examples(self) -> None:
        recs = many(149, lambda i: features(me=side(hang=1)))
        self.assertEqual(A.example_rows(recs, "bullet", "hang"), [])
        self.assertEqual(len(A.example_rows(recs + many(1, lambda i: features(me=side(hang=1)), start=149),
                                            "bullet", "hang", limit=48)), 48)

    def test_subtype_kinds_merge_hang_and_loss_events(self) -> None:
        fen = "8/8/8/8/8/8/8/K6k w - - 0 1"

        def ev(ply: int, sub: str | None = None) -> dict:
            out = {"ply": ply, "fen_before": fen, "played_uci": "a1a2", "better_uci": None}
            return {**out, "subtype": sub} if sub else out

        def make(i: int) -> dict:
            me = side()
            me["events"]["hang"] = [ev(10, "moved_into_attack"), ev(14, "ignored_threat")]
            me["events"]["material_loss"] = [ev(10, "moved_into_attack"), ev(12, "moved_into_attack"),
                                             ev(30, "other")]
            me["events"]["kingside_pawn_push"] = [ev(21)]
            me["events"]["uncastled_open_center"] = [ev(23)]
            opp = side()
            opp["events"]["hang"] = [ev(11, "ignored_threat")]
            return features(me=me, opp=opp)
        recs = many(200, make)
        moved = A.example_rows(recs, "bullet", "moved_into_attack", limit=4)
        self.assertEqual([(r["game_id"], r["ply"]) for r in moved],
                         [("gbullet00199", 10), ("gbullet00199", 12), ("gbullet00198", 10), ("gbullet00198", 12)])
        self.assertEqual([r["ply"] for r in A.example_rows(recs, "bullet", "ignored_threat", limit=2)], [14, 14])
        self.assertEqual([r["ply"] for r in A.example_rows(recs, "bullet", "kingside_pawn_push", limit=2)], [21, 21])
        self.assertEqual(A.example_rows(recs, "bullet", "uncastled_open_center", limit=1)[0]["ply"], 23)
        self.assertEqual((moved[0]["lost_square"], moved[0]["attacker_square"]), (None, None))   # hand-made event
        # Subtype examples have the same shape (internal fields such as `subtype` are left out).
        self.assertEqual(set(moved[0]), {"game_id", "ply", "end_time", "fen_before", "played_uci", "better_uci",
                                         "my_color", "opp_rating", "lost_square", "attacker_square"})

    def test_unrated_games_give_no_examples(self) -> None:
        recs = many(10, lambda i: features(me=side(hang=1)), rated=0)
        self.assertEqual(A.example_rows(copy.deepcopy(recs), "bullet", "hang"), [])


if __name__ == "__main__":
    unittest.main()
