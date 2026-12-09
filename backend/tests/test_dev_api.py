"""The /api/dev router: mounted once, engine lab budgets/cache, probe fields, response shapes.
TestClient is used without `with`, so the lifespan (real engine startup) does not run; the engines are fake.
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

# Point at a temporary DB before importing chess_tutor (never touch data/tutor.db).
_TMP = tempfile.mkdtemp(prefix="test_dev_api_")
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["CHESS_TUTOR_DB"] = str(Path(_TMP) / "tutor.db")
os.environ["CHESS_TUTOR_DEV"] = "1"

from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor.analysis.engine_loop import PoolStats  # noqa: E402
from chess_tutor.api import dev as dev_api  # noqa: E402
from chess_tutor.dev import experiments as exp  # noqa: E402
from chess_tutor.dev import sim as sim_module  # noqa: E402
from chess_tutor.settings import get_settings, reset_settings  # noqa: E402

reset_settings()
REPO = Path(__file__).resolve().parents[2]

START = "rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1"


class FakeAppPool:
    def __init__(self, name: str, size: int, available: int, pid_base: int):
        self.name, self.size, self.available, self.pid_base = name, size, available, pid_base
        self.threads, self.hash_mb = 1, 256

    def stats(self) -> PoolStats:
        return PoolStats(name=self.name, size=self.size, available=self.available, searches=3,
                         failures=0, leases_waited=0, engine_id="abc/T1", threads=1, hash_mb=256)

    def pids(self) -> list[int]:
        return [self.pid_base + i for i in range(self.size)]


class FakeEngines:
    def __init__(self, chat_available: int = 2, batch_available: int = 4):
        self.chat = FakeAppPool("chat", 2, chat_available, 100)
        self.batch = FakeAppPool("batch", 4, batch_available, 200)
        self.loop = object()
        self.exe = Path("stockfish.exe")
        self.engine_id = "abc/T1"


def make_client(engines: FakeEngines | None = None) -> TestClient:
    app = FastAPI()
    app.include_router(dev_api.router, prefix="/api/dev")   # same mount as app.py
    if engines is not None:
        app.state.engines = engines
    return TestClient(app)


class MountTest(unittest.TestCase):
    """Dev endpoints are mounted once: no duplicate `/api/dev/api/dev/*` routes (hidden from the schema or not)."""

    def test_single_mount(self):
        client = make_client()
        self.assertEqual(client.get("/api/dev/perf").status_code, 200)
        self.assertEqual(client.get("/api/dev/api/dev/perf").status_code, 404)
        self.assertEqual(client.get("/perf").status_code, 404)
        self.assertEqual(client.post("/api/dev/api/dev/sim", json={}).status_code, 404)

    def test_real_app_mounts_once(self):
        self.assertTrue(get_settings().dev)
        from chess_tutor.api.app import create_app
        # No `with` — the lifespan (real engine start-up) does not run.
        client = TestClient(create_app(get_settings()), base_url="http://127.0.0.1")
        self.assertEqual(client.get("/api/dev/perf").status_code, 200)
        self.assertEqual(client.get("/api/dev/api/dev/perf").status_code, 404)
        paths = list(client.app.openapi()["paths"])
        self.assertIn("/api/dev/health", paths)
        self.assertFalse([p for p in paths if "/api/dev/api/dev" in p])


class EngineSearchTest(unittest.TestCase):
    def _search(self, body: dict) -> tuple[dict, dict]:
        seen: dict = {}

        async def fake_analyse(pool, board, budget, my_color, **kwargs):
            seen.update(pool=pool, budget=budget, **kwargs)
            return SimpleNamespace(to_dict=lambda: {"budget_key": budget.key}, time_capped=False)

        engines = FakeEngines()
        with mock.patch("chess_tutor.analysis.cache.analyse_cached", fake_analyse):
            res = make_client(engines).post("/api/dev/engine/search", json={"fen": START, **body})
        self.assertEqual(res.status_code, 200, res.text)
        return seen, res.json()

    def test_depth_mode_drops_default_nodes_and_skips_cache(self):
        seen, payload = self._search({"depth": 12})
        self.assertIsNone(seen["budget"].nodes)
        self.assertEqual(seen["budget"].depth, 12)
        self.assertFalse(seen["use_cache"])
        self.assertFalse(seen["store"])
        self.assertIsNone(payload["named_budget"])

    def test_explicit_null_nodes_with_depth(self):
        seen, _ = self._search({"depth": 12, "nodes": None})
        self.assertIsNone(seen["budget"].nodes)

    def test_named_budget_shape_uses_cache(self):
        seen, payload = self._search({"nodes": 800_000, "time_s": 15.0, "multipv": 3})
        self.assertEqual(payload["named_budget"], "base")
        self.assertTrue(seen["use_cache"])
        self.assertTrue(seen["store"])

    def test_off_shape_budget_does_not_store(self):
        seen, payload = self._search({"nodes": 123_456})
        self.assertIsNone(payload["named_budget"])
        self.assertFalse(seen["store"])


class ProbeTest(unittest.TestCase):
    def test_unknown_fields_are_rejected_before_any_call(self):
        called = mock.AsyncMock()
        with mock.patch.object(exp, "llm_probe", called):
            res = make_client().post("/api/dev/llm/probe",
                                     json={"confirm": True, "fen": START, "question": "?"})
        self.assertEqual(res.status_code, 422)
        called.assert_not_called()

    def test_without_confirm_is_refused(self):
        res = make_client().post("/api/dev/llm/probe", json={"user": "hi"})
        self.assertEqual(res.status_code, 428)


class ShapeTest(unittest.TestCase):
    """The shape the frontend reads (the Dev* types in types/)."""

    def tearDown(self):
        sim_module.clear()

    def test_sim_post_returns_envelope(self):
        res = make_client().post("/api/dev/sim", json={"fake_llm": True})
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["sim"]["fake_llm"]["enabled"])
        self.assertTrue(body["sim"]["active"])
        self.assertIn("updated_at", body["sim"])
        res = make_client().post("/api/dev/sim", json={"fake_llm": False})
        self.assertFalse(res.json()["sim"]["fake_llm"]["enabled"])

    def test_health_pools_and_pids(self):
        engines = FakeEngines(chat_available=1)
        with mock.patch.object(dev_api, "_llm_identity", lambda: {"provider": None, "model": None}), \
                mock.patch.object(dev_api, "_count_stockfish", lambda: {"stockfish": 0}):
            res = make_client(engines).get("/api/dev/health?fresh=true")
        self.assertEqual(res.status_code, 200, res.text)
        engine = res.json()["engine"]
        self.assertEqual(engine["pids"], [100, 101, 200, 201, 202, 203])
        chat = engine["pools"][0]
        self.assertEqual({k: chat[k] for k in ("name", "size", "available", "leases_waited")},
                         {"name": "chat", "size": 2, "available": 1, "leases_waited": 0})
        self.assertNotIn("pids", chat)
        self.assertIn("sim", res.json())

    def test_bench_artifacts_shape(self):
        client = make_client()
        listing = client.get("/api/dev/bench/artifacts").json()
        self.assertIn("artifacts", listing)
        first = listing["artifacts"][0]
        self.assertEqual(set(first), {"name", "source", "path", "size_bytes", "modified"})
        one = client.get("/api/dev/bench/artifacts", params={"name": "tagger_cost"}).json()
        self.assertEqual(one["name"], "tagger_cost")
        self.assertIn("data", one)

    def test_experiment_list_and_bad_bench_args(self):
        client = make_client()
        listing = client.get("/api/dev/experiments").json()
        self.assertIn("drop_method", listing["kinds"])
        self.assertNotIn("h14_engine_build", listing["kinds"])
        res = client.post("/api/dev/experiments", json={
            "kind": "bench_script", "budget_s": 30,
            "params": {"script": "h14_engine_build", "args": ["--extra", r"\\host\share\x.exe"]}})
        self.assertEqual(res.status_code, 400)
        res = client.post("/api/dev/experiments", json={
            "kind": "bench_script", "budget_s": 30, "params": {"script": "llm_smoke"}})
        self.assertEqual(res.status_code, 428)

    def test_uses_temp_db(self):
        self.assertNotEqual(get_settings().db_path.resolve(), (REPO / "data" / "tutor.db").resolve())

    def test_dev_fields_are_locale_neutral(self):
        """Dev payload keys carry no `_ko` suffix, the error envelope every route shares included."""
        import ast

        backend = REPO / "backend" / "chess_tutor"
        sources = [backend / "api" / "dev.py", *(backend / "dev").glob("*.py")]
        found = []
        for path in sources:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Dict):
                    found += [(path.name, key.value) for key in node.keys
                              if isinstance(key, ast.Constant) and str(key.value).endswith("_ko")]
        self.assertEqual(found, [])

    def test_lint_issues_use_detail(self):
        from chess_tutor.dev.factsheet_lint import lint_factsheet

        report = lint_factsheet({"schema": "wrong"})
        self.assertIn("checked", report)
        self.assertTrue(report["issues"])
        self.assertTrue(all(set(issue) >= {"severity", "kind", "path", "detail"} for issue in report["issues"]))


class FakeLlmStreamTest(unittest.TestCase):
    def test_no_gap_after_the_last_chunk(self):
        import asyncio

        async def collect():
            return [c async for c in sim_module.fake_llm_stream()]

        sleep = mock.AsyncMock()
        with mock.patch.object(sim_module, "fake_llm_config", return_value={"ttft_ms": 0, "gap_ms": 5}), \
                mock.patch.object(sim_module, "fake_llm_chunks", return_value=["a", "b", "c"]), \
                mock.patch.object(sim_module.asyncio, "sleep", sleep):
            chunks = asyncio.run(collect())
        self.assertEqual(chunks, ["a", "b", "c"])
        self.assertEqual(sleep.await_count, 2)          # matches `fake_llm_estimate`: (chunks - 1) gaps


if __name__ == "__main__":
    unittest.main()
