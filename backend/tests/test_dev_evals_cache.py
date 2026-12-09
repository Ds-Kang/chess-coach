"""Engine cache size report and prune (`chess_tutor.dev.evals_cache`) on a temporary DB; no engine, no `data/`."""
from __future__ import annotations

import io
import sqlite3
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path

from chess_tutor import db
from chess_tutor.analysis.engine_loop import BUDGETS
from chess_tutor.dev import evals_cache

ENGINE = "sf-test/T1"
OLD_SCREEN = "n40000/t3/mpv3"


class ReadableTest(unittest.TestCase):
    def test_named_budgets_and_multipv_overrides_are_readable(self):
        keys = evals_cache.readable_budgets()
        self.assertTrue({b.key for b in BUDGETS.values()} <= keys.keys())
        self.assertIn("n150000/t5/mpv3", keys)      # threat with `?multipv=3`
        self.assertNotIn(OLD_SCREEN, keys)
        self.assertNotIn("n800000/t15/mpv6", keys)  # above `MAX_MULTIPV`

    def test_only_single_thread_pools_are_readable(self):
        self.assertTrue(evals_cache.readable_engine("sf-abc/T1"))
        self.assertTrue(evals_cache.readable_engine("sf-abc/T1/H128"))
        self.assertFalse(evals_cache.readable_engine("sf-abc/T4"))
        self.assertFalse(evals_cache.readable_engine("sf-abc"))


class SuspectReasonTest(unittest.TestCase):
    def test_node_budget(self):
        base = BUDGETS["base"]
        reason = evals_cache.suspect_reason
        self.assertIsNone(reason(base, 800_713, 20))
        self.assertIsNone(reason(base, 39_049, 245))            # stopped on its own (forced mate)
        self.assertIsNone(reason(base, None, None))
        self.assertEqual(reason(base, 39_049, 14), "truncated")
        self.assertEqual(reason(base, 2_400_000, 24), "other mode")

    def test_depth_budget(self):
        deep = BUDGETS["style_deep"]
        reason = evals_cache.suspect_reason
        self.assertIsNone(reason(deep, 1_234_567, 16))
        self.assertEqual(reason(deep, 50_000, 12), "truncated")
        self.assertEqual(reason(deep, 900_000, 22), "other mode")


class PruneTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.path = self.dir / "tutor.db"
        conn = sqlite3.connect(self.path)
        conn.executescript(db.DDL)
        rows = [
            ("p1", ENGINE, BUDGETS["base"].key),
            ("p2", ENGINE, BUDGETS["chat"].key),
            ("p1", ENGINE, "n150000/t5/mpv3"),
            ("p1", "sf-test/T1/H128", BUDGETS["base"].key),
            ("p1", ENGINE, OLD_SCREEN),
            ("p2", ENGINE, OLD_SCREEN),
            ("p1", "sf-test/T2", BUDGETS["base"].key),
            ("p1", "sf-other/T1", BUDGETS["base"].key),
        ]
        conn.executemany("INSERT INTO evals (pos_key, engine_id, budget_key, multipv_json, created_at) "
                         "VALUES (?, ?, ?, '[]', 0)", rows)
        conn.commit()
        conn.close()

    def keys(self, path: Path | None = None) -> set[tuple[str, str, str]]:
        conn = sqlite3.connect(path or self.path)
        try:
            return set(conn.execute("SELECT pos_key, engine_id, budget_key FROM evals"))
        finally:
            conn.close()

    def backups(self) -> list[Path]:
        return sorted(self.dir.glob("tutor.before-evals-prune-*.db"))

    def run_cli(self, *args: str) -> tuple[int, str]:
        out = io.StringIO()
        code = evals_cache.main([args[0], "--db", str(self.path), *args[1:]], out=out)
        return code, out.getvalue()

    def test_report_lists_groups_and_changes_nothing(self):
        before = self.keys()
        code, text = self.run_cli("report")
        self.assertEqual(code, 0)
        self.assertIn("total: 8 rows", text)
        self.assertIn("prunable: 3 rows", text)
        self.assertEqual(self.keys(), before)
        self.assertEqual(self.backups(), [])

    def test_prune_is_a_dry_run_by_default(self):
        before = self.keys()
        code, text = self.run_cli("prune")
        self.assertEqual(code, 0)
        self.assertIn("dry run", text)
        self.assertEqual(self.keys(), before)
        self.assertEqual(self.backups(), [])

    def test_apply_backs_up_then_deletes_only_unreadable_rows(self):
        before = self.keys()
        code, text = self.run_cli("prune", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("deleted 3 rows", text)
        self.assertEqual(self.keys(), before - {("p1", ENGINE, OLD_SCREEN), ("p2", ENGINE, OLD_SCREEN),
                                                ("p1", "sf-test/T2", BUDGETS["base"].key)})
        [backup] = self.backups()
        self.assertEqual(self.keys(backup), before)

    def test_engine_flag_drops_a_whole_engine(self):
        code, _ = self.run_cli("prune", "--apply", "--vacuum", "--engine", "sf-other/T1")
        self.assertEqual(code, 0)
        self.assertEqual({engine for _, engine, _ in self.keys()}, {ENGINE, "sf-test/T1/H128"})

    def test_nothing_to_delete_makes_no_backup(self):
        self.run_cli("prune", "--apply")
        for backup in self.backups():
            backup.unlink()
        code, text = self.run_cli("prune", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("nothing to delete", text)
        self.assertEqual(self.backups(), [])

    def add_suspects(self) -> set[tuple[str, str, str]]:
        """A truncated and an other-mode row under the base key, and a short row under an unreadable key."""
        conn = sqlite3.connect(self.path)
        conn.executemany("INSERT INTO evals (pos_key, engine_id, budget_key, nodes, depth, multipv_json, created_at) "
                         "VALUES (?, ?, ?, ?, ?, '[]', 0)",
                         [("8/8/8/8/8/8/8/K6k w - - 0", ENGINE, BUDGETS["base"].key, 39_049, 14),
                          ("p4", ENGINE, BUDGETS["base"].key, 2_400_000, 24),
                          ("p5", ENGINE, BUDGETS["base"].key, 800_200, 22),
                          ("p6", ENGINE, OLD_SCREEN, 100, 3)])
        conn.commit()
        conn.close()
        return {("8/8/8/8/8/8/8/K6k w - - 0", ENGINE, BUDGETS["base"].key), ("p4", ENGINE, BUDGETS["base"].key)}

    def test_report_counts_suspect_rows_without_positions(self):
        self.add_suspects()
        code, text = self.run_cli("report")
        self.assertEqual(code, 0)
        self.assertIn("suspect rows (nodes/depth do not fit the budget key): 2", text)
        self.assertIn("truncated", text)
        self.assertIn("other mode", text)
        self.assertNotIn("8/8/8", text)

    def test_suspect_rows_are_kept_unless_asked(self):
        suspect = self.add_suspects()
        self.run_cli("prune", "--apply")
        self.assertTrue(suspect <= self.keys())

    def test_suspect_flag_backs_up_then_drops_them(self):
        suspect = self.add_suspects()
        self.run_cli("prune", "--apply")                 # unreadable groups first: then only suspects are left
        for backup in self.backups():
            backup.unlink()
        before = self.keys()
        code, text = self.run_cli("prune", "--suspect")
        self.assertEqual((code, self.keys()), (0, before))
        code, text = self.run_cli("prune", "--suspect", "--apply")
        self.assertEqual(code, 0)
        self.assertIn("deleted 2 rows", text)
        self.assertEqual(self.keys(), before - suspect)
        [backup] = self.backups()
        self.assertEqual(self.keys(backup), before)

    def test_missing_file_is_refused_without_creating_it(self):
        missing = self.dir / "missing.db"
        with redirect_stderr(io.StringIO()):
            code = evals_cache.main(["prune", "--db", str(missing), "--apply"], out=io.StringIO())
        self.assertEqual(code, 2)
        self.assertFalse(missing.exists())


if __name__ == "__main__":
    unittest.main()
