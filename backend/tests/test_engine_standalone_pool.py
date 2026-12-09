"""`engine_loop.standalone_pool` closes in pool.close() -> loop.stop() order however it ends.

No engine or loop thread is started: `EngineLoop`, `EnginePool` and `find_engine` are faked.
"""
from __future__ import annotations

import unittest
from pathlib import Path
from unittest import mock

from chess_tutor.analysis import engine_loop


class Recorder:
    def __init__(self, *, start_fails: bool = False, close_fails: bool = False) -> None:
        self.calls: list[str] = []
        self.pool_kwargs: dict = {}
        self.start_fails = start_fails
        self.close_fails = close_fails

    def patches(self):
        rec = self

        class FakeLoop:
            def start(self) -> None:
                rec.calls.append("loop.start")

            def stop(self) -> None:
                rec.calls.append("loop.stop")

        class FakePool:
            def __init__(self, name, size, *, loop, exe, threads=1, hash_mb=256) -> None:
                rec.pool_kwargs = {"name": name, "size": size, "loop": loop, "exe": exe,
                                   "threads": threads, "hash_mb": hash_mb}

            def start(self) -> None:
                rec.calls.append("pool.start")
                if rec.start_fails:
                    raise RuntimeError("3번째 엔진이 안 떴다")

            def close(self) -> None:
                rec.calls.append("pool.close")
                if rec.close_fails:
                    raise OSError("닫다가 실패")

        return [
            mock.patch.object(engine_loop, "EngineLoop", FakeLoop),
            mock.patch.object(engine_loop, "EnginePool", FakePool),
            mock.patch.object(engine_loop, "find_engine", lambda: Path("found-by-find_engine.exe")),
        ]


class StandalonePoolTest(unittest.TestCase):
    def run_with(self, rec: Recorder, body=None, **kwargs):
        patchers = rec.patches()
        for p in patchers:
            self.enterContext(p)
        with engine_loop.standalone_pool("bench", 3, **kwargs) as (loop, pool):
            rec.calls.append("body")
            if body is not None:
                body(loop, pool)

    def test_normal_exit_closes_pool_then_loop(self):
        rec = Recorder()
        self.run_with(rec, exe=Path("sf.exe"), threads=1, hash_mb=64)
        self.assertEqual(rec.calls, ["loop.start", "pool.start", "body", "pool.close", "loop.stop"])
        self.assertEqual(rec.pool_kwargs["exe"], Path("sf.exe"))
        self.assertEqual((rec.pool_kwargs["name"], rec.pool_kwargs["size"]), ("bench", 3))
        self.assertEqual((rec.pool_kwargs["threads"], rec.pool_kwargs["hash_mb"]), (1, 64))

    def test_start_failure_still_closes_pool_then_loop(self):
        rec = Recorder(start_fails=True)
        with self.assertRaises(RuntimeError):
            self.run_with(rec, exe=Path("sf.exe"))
        self.assertEqual(rec.calls, ["loop.start", "pool.start", "pool.close", "loop.stop"])

    def test_body_failure_closes_pool_then_loop(self):
        rec = Recorder()

        def boom(loop, pool):
            raise ValueError("본문 실패")

        with self.assertRaises(ValueError):
            self.run_with(rec, boom, exe=Path("sf.exe"))
        self.assertEqual(rec.calls, ["loop.start", "pool.start", "body", "pool.close", "loop.stop"])

    def test_close_failure_still_stops_loop(self):
        rec = Recorder(close_fails=True)
        with self.assertRaises(OSError):
            self.run_with(rec, exe=Path("sf.exe"))
        self.assertEqual(rec.calls, ["loop.start", "pool.start", "body", "pool.close", "loop.stop"])

    def test_yields_the_loop_and_pool_it_made(self):
        rec = Recorder()
        seen = {}
        self.run_with(rec, lambda loop, pool: seen.update(loop=loop, pool=pool), exe=Path("sf.exe"))
        self.assertIs(seen["loop"], rec.pool_kwargs["loop"])
        self.assertIsInstance(seen["pool"], engine_loop.EnginePool)

    def test_defaults_find_engine(self):
        rec = Recorder()
        self.run_with(rec)
        self.assertEqual(rec.pool_kwargs["exe"], Path("found-by-find_engine.exe"))
        self.assertEqual((rec.pool_kwargs["threads"], rec.pool_kwargs["hash_mb"]), (1, 256))


class EnginesCloseTest(unittest.TestCase):
    """`Engines.close`: both pools close and the loop stops last, even when a pool's close raises."""

    def make(self, fail: str | None):
        calls: list[str] = []

        class Part:
            def __init__(self, name: str) -> None:
                self.name = name

            def close(self) -> None:
                calls.append(f"{self.name}.close")
                if self.name == fail:
                    raise OSError(self.name)

            def stop(self) -> None:
                calls.append(f"{self.name}.stop")

        engines = engine_loop.Engines(loop=Part("loop"), chat=Part("chat"), batch=Part("batch"), exe=Path("sf.exe"))
        return engines, calls

    def test_order(self):
        engines, calls = self.make(None)
        engines.close()
        self.assertEqual(calls, ["chat.close", "batch.close", "loop.stop"])

    def test_chat_failure_still_closes_batch_and_stops_loop(self):
        for fail in ("chat", "batch"):
            with self.subTest(fail):
                engines, calls = self.make(fail)
                with self.assertRaises(OSError):
                    engines.close()
                self.assertEqual(calls, ["chat.close", "batch.close", "loop.stop"])


if __name__ == "__main__":
    unittest.main()
