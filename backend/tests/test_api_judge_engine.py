"""Judgements from several engines: reads prefer the running engine per ply and fall back to other engines' rows,
counts stay duplicate-free, the game detail names the judging engine and offers a re-judge, a decline is kept per
game and running engine, and a game pass under a new engine id judges every ply again."""
from __future__ import annotations

import unittest

from tests.api_harness import SCHOLAR, FakeEngines, fresh_settings, open_client, set_my_color

from chess_tutor import app_settings, db  # noqa: E402
from chess_tutor.analysis.accuracy import move_accuracy, win_percent  # noqa: E402
from chess_tutor.api.games import _claimer_before, preferred_rows  # noqa: E402
from chess_tutor.importers import import_pgn  # noqa: E402
from chess_tutor.jobs.runner import JobRunner  # noqa: E402
from tests.engine_fakes import ENGINE_ID, temp_file  # noqa: E402

OLD = "sf-old0000000/T1"
PLIES = 7


AFTER = {"ok": 0.1, "blunder": -3.0}
"""The after-move score per label: an ok move keeps the 0.1, a blunder drops to −3."""


def judge(game_id: str, ply: int, label: str, engine_id: str, budget_key: str = "base-key") -> None:
    with db.write() as conn:
        conn.execute(
            'INSERT INTO judgements (game_id, ply, engine_id, budget_key, "drop", label, score_before, score_after) '
            "VALUES (?,?,?,?,?,?,?,?)",
            (game_id, ply, engine_id, budget_key, 0.0, label, 0.1, AFTER.get(label, 0.1)))


def name_engine(engine_id: str, name: str) -> None:
    with db.write() as conn:
        conn.execute("INSERT INTO engine_names (engine_id, name, seen_at) VALUES (?, ?, 1)", (engine_id, name))


class NamedEngines(FakeEngines):
    name = "Stockfish Test"


class ReadPreferenceTest(unittest.TestCase):

    def setUp(self) -> None:
        self.c = open_client(self, fresh_settings(), engines=NamedEngines())
        self.gid = self.c.post("/api/games/import/pgn", json={"pgn": SCHOLAR}).json()["game_id"]
        set_my_color(self.gid, "white")

    def labels(self) -> dict[int, str]:
        rows = self.c.get(f"/api/games/{self.gid}/judgements").json()
        self.assertEqual([r["ply"] for r in rows], sorted({r["ply"] for r in rows}))     # one row per ply
        return {r["ply"]: r["label"] for r in rows}

    def engine(self) -> dict:
        return self.c.get(f"/api/games/{self.gid}").json()["judge_engine"]

    def test_never_judged_has_no_engine_and_no_offer(self) -> None:
        info = self.engine()
        self.assertIsNone(info["judged_by"])
        self.assertEqual(info["running"], {"engine_id": ENGINE_ID, "name": "Stockfish Test", "fallback": False})
        self.assertFalse(info["differs"])
        self.assertTrue(info["can_rejudge"])

    def test_old_engine_rows_show_until_the_running_engine_judges_the_ply(self) -> None:
        for ply in range(1, PLIES + 1):
            judge(self.gid, ply, "blunder", OLD)
        name_engine(OLD, "Old Fish 1")
        self.assertEqual(set(self.labels().values()), {"blunder"})
        info = self.engine()
        self.assertEqual(info["judged_by"], {"engine_id": OLD, "name": "Old Fish 1"})
        self.assertEqual((info["differs"], info["other_plies"], info["declined"]), (True, PLIES, False))

        # Half re-judged: new rows where they exist, old ones elsewhere, never both.
        for ply in (1, 2, 3):
            judge(self.gid, ply, "ok", ENGINE_ID)
        self.assertEqual(self.labels(), {1: "ok", 2: "ok", 3: "ok", 4: "blunder", 5: "blunder", 6: "blunder",
                                         7: "blunder"})
        self.assertEqual(self.engine()["other_plies"], 4)
        item = self.c.get("/api/games").json()["items"][0]
        self.assertEqual(item["analysis"]["done"], PLIES)
        # Plies 1–5 are book moves; White's ply 7 is still the old engine's blunder, Black's ply 6 too.
        blunder = round(move_accuracy(win_percent(0.1), win_percent(-3.0)), 1)
        self.assertEqual(item["analysis"]["accuracy"], {"white": blunder, "black": blunder})

        for ply in range(4, PLIES + 1):
            judge(self.gid, ply, "ok", ENGINE_ID)
        self.assertEqual(set(self.labels().values()), {"ok"})
        info = self.engine()
        self.assertEqual(info["judged_by"], {"engine_id": ENGINE_ID, "name": "Stockfish Test"})
        self.assertFalse(info["differs"])
        self.assertEqual(self.c.get("/api/games").json()["items"][0]["analysis"]["accuracy"],
                         {"white": 100.0, "black": 100.0})
        self.assertEqual(self.c.get("/api/games?analysis=done").json()["total_estimate"], 1)

    def test_running_engine_wins_over_a_better_budget_of_another_engine(self) -> None:
        judge(self.gid, 1, "blunder", OLD, budget_key="base-key")
        judge(self.gid, 1, "ok", ENGINE_ID, budget_key="screen-key")
        self.assertEqual(self.labels(), {1: "ok"})

    def test_decline_is_kept_for_this_game_and_running_engine(self) -> None:
        judge(self.gid, 1, "blunder", OLD)
        r = self.c.post(f"/api/games/{self.gid}/judge-engine/decline")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"game_id": self.gid, "engine_id": ENGINE_ID, "declined": True})
        info = self.engine()
        self.assertTrue(info["differs"] and info["declined"])
        self.assertEqual(self.labels(), {1: "blunder"})              # nothing deleted or re-judged
        self.assertEqual(self.c.post("/api/games/nope/judge-engine/decline").status_code, 404)

        # Another running engine asks again.
        with db.write() as conn:
            conn.execute("UPDATE rejudge_declined SET engine_id = 'sf-other000000/T1'")
        self.assertFalse(self.engine()["declined"])

    def test_engine_name_is_recorded_at_startup(self) -> None:
        self.assertEqual(db.query_one("SELECT name FROM engine_names WHERE engine_id=?", (ENGINE_ID,))["name"],
                         "Stockfish Test")


class FallbackTest(unittest.TestCase):

    def test_bundled_stand_in_for_a_custom_engine_is_flagged(self) -> None:
        settings = fresh_settings()
        app_settings.update(engine_path=str(temp_file(self, "my-engine.exe", "")))
        c = open_client(self, settings, engines=NamedEngines())          # FakeEngines is not `custom`
        gid = c.post("/api/games/import/pgn", json={"pgn": SCHOLAR}).json()["game_id"]
        judge(gid, 1, "ok", OLD)
        info = c.get(f"/api/games/{gid}").json()["judge_engine"]
        self.assertTrue(info["running"]["fallback"])
        self.assertTrue(info["differs"])

    def test_the_chosen_engine_is_no_fallback(self) -> None:
        c = open_client(self, fresh_settings(), engines=NamedEngines())
        gid = c.post("/api/games/import/pgn", json={"pgn": SCHOLAR}).json()["game_id"]
        self.assertFalse(c.get(f"/api/games/{gid}").json()["judge_engine"]["running"]["fallback"])


class ClaimerBeforeTest(unittest.TestCase):

    def test_reads_the_shown_row_even_without_a_score(self) -> None:
        rows = [{"ply": 7, "engine_id": OLD, "budget_key": "base-key", "score_before": 1.5},
                {"ply": 7, "engine_id": ENGINE_ID, "budget_key": "base-key", "score_before": None}]
        # The running engine's row is the one shown; another engine's score is not borrowed.
        self.assertIsNone(_claimer_before(rows, 7, ENGINE_ID))
        self.assertEqual(_claimer_before(rows, 7, OLD), 1.5)
        self.assertIsNone(_claimer_before(rows, 6, ENGINE_ID))


class WithoutEnginesTest(unittest.TestCase):

    def test_no_offer_and_a_stable_engine_choice(self) -> None:
        c = open_client(self, fresh_settings(), engines=None)
        gid = c.post("/api/games/import/pgn", json={"pgn": SCHOLAR}).json()["game_id"]
        for ply in range(1, PLIES + 1):
            judge(gid, ply, "ok", OLD)
        judge(gid, 2, "blunder", "sf-stray000000/T1")
        info = c.get(f"/api/games/{gid}").json()["judge_engine"]
        self.assertEqual(info["judged_by"], {"engine_id": OLD, "name": None})
        self.assertIsNone(info["running"])
        self.assertFalse(info["differs"] or info["can_rejudge"])
        # The engine with the most rows in the game wins every ply it judged.
        self.assertEqual({r["label"] for r in c.get(f"/api/games/{gid}/judgements").json()}, {"ok"})
        self.assertEqual(c.post(f"/api/games/{gid}/judge-engine/decline").status_code, 503)

    def test_preferred_rows_weighs_engines_per_game(self) -> None:
        rows = [{"game_id": "a", "ply": 1, "engine_id": "x", "budget_key": "k", "label": "a-x"},
                {"game_id": "a", "ply": 1, "engine_id": "y", "budget_key": "k", "label": "a-y"},
                {"game_id": "a", "ply": 2, "engine_id": "y", "budget_key": "k", "label": "a-y"},
                {"game_id": "b", "ply": 1, "engine_id": "x", "budget_key": "k", "label": "b-x"},
                {"game_id": "b", "ply": 1, "engine_id": "y", "budget_key": "k", "label": "b-y"},
                {"game_id": "b", "ply": 2, "engine_id": "x", "budget_key": "k", "label": "b-x"}]
        best = preferred_rows(rows, key=lambda r: (r["game_id"], r["ply"]))
        self.assertEqual(best[("a", 1)]["label"], "a-y")
        self.assertEqual(best[("b", 1)]["label"], "b-x")
        self.assertEqual(preferred_rows(rows, key=lambda r: (r["game_id"], r["ply"]),
                                        engine_id="x")[("a", 1)]["label"], "a-x")


class RejudgePassTest(unittest.IsolatedAsyncioTestCase):
    """The re-judge is the normal game pass: under a new engine id it searches and writes every ply again."""

    def setUp(self) -> None:
        fresh_settings()
        self.gid = import_pgn(SCHOLAR).id
        self.engines = FakeEngines()
        self.runner = JobRunner(self.engines)

    async def asyncTearDown(self) -> None:
        await self.runner.shutdown()

    async def run_pass(self) -> None:
        handle = await self.runner.start_game_pass(self.gid)
        await handle.task
        self.assertEqual(handle.state, "done")

    def rows(self, engine_id: str) -> int:
        return db.scalar("SELECT COUNT(*) FROM judgements WHERE game_id=? AND engine_id=?", (self.gid, engine_id))

    async def test_new_engine_id_judges_every_ply_and_keeps_the_old_rows(self) -> None:
        self.engines.batch.engine_id = OLD
        await self.run_pass()
        searched = len(self.engines.batch.calls)
        self.assertGreater(searched, 0)
        self.assertEqual(self.rows(OLD), PLIES)

        self.engines.batch.engine_id = ENGINE_ID
        await self.run_pass()
        # The old engine's cache is not reused: every position is searched again.
        self.assertEqual(len(self.engines.batch.calls), 2 * searched)
        self.assertEqual(self.rows(ENGINE_ID), PLIES)
        self.assertEqual(self.rows(OLD), PLIES)


if __name__ == "__main__":
    unittest.main()
