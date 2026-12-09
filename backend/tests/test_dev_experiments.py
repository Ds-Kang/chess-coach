"""Dev experiment runner: bench script allow-list, engine size caps, temporary pool cleanup, tree kill. Pools are
fakes; no engine or LLM is started."""
from __future__ import annotations

import asyncio
import atexit
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import chess
import chess.engine

# Point at a temporary DB before importing chess_tutor (never touch data/tutor.db).
_TMP = tempfile.mkdtemp(prefix="test_dev_exp_")
atexit.register(shutil.rmtree, _TMP, ignore_errors=True)
os.environ["CHESS_TUTOR_DB"] = str(Path(_TMP) / "tutor.db")
os.environ["CHESS_TUTOR_DEV"] = "1"

from chess_tutor.analysis.engine_loop import EngineHung  # noqa: E402
from chess_tutor.dev import experiments as exp  # noqa: E402
from chess_tutor.dev import temp_pools  # noqa: E402  (EnginePool, kill_pids and SHUTDOWN_WAIT_S are patched here)
from chess_tutor.settings import reset_settings  # noqa: E402

reset_settings()


class BenchArgsTest(unittest.TestCase):
    def test_extra_is_rejected(self):
        # `--extra` must not run an arbitrary exe (UNC paths included).
        with self.assertRaises(exp.ExperimentError):
            exp._validate_args("h14_engine_build", ["--extra", r"\\attacker\s\x.exe"])
        with self.assertRaises(exp.ExperimentError):
            exp._validate_args("h14_engine_build", [r"--extra=\\attacker\s\x.exe"])

    def test_unknown_and_out_are_rejected(self):
        for args in (["--bogus", "1"], ["--out", "docs/bench/h14_engine_build.json"],
                     ["--out=x.json"], ["positional"], ["--base", "http://evil"]):
            with self.subTest(args=args), self.assertRaises(exp.ExperimentError):
                exp._validate_args("llm_smoke" if "--base" in args else "h14_engine_build", args)

    def test_ranges_and_patterns(self):
        bad = [
            ("h14_engine_build", ["--threads", "999"]),
            ("h14_engine_build", ["--hash", "65536"]),
            ("h14_engine_build", ["--repeat", "-1"]),
            ("h14_engine_build", ["--repeat", "nan"]),
            ("h14_engine_build", ["--timeout", "inf"]),
            ("llm_smoke", ["--provider", "A,Z"]),
            ("h14_engine_build", ["--repeat", "5", "--repeat", "6"]),
            ("h14_engine_build", ["--repeat"]),
            ("h14_engine_build", ["--threads", "1", "64"]),
            ("llm_smoke", ["--model", "-rf"]),
        ]
        for name, args in bad:
            with self.subTest(name=name, args=args), self.assertRaises(exp.ExperimentError):
                exp._validate_args(name, args)

    def test_valid_args_are_normalized(self):
        self.assertEqual(exp._validate_args("h14_engine_build", ["--threads", "1", "8", "--repeat=3"]),
                         ["--threads", "1", "8", "--repeat", "3"])
        self.assertEqual(exp._validate_args("llm_smoke", ["--provider", "anthropic", "--model=claude-haiku-5-5"]),
                         ["--provider", "anthropic", "--model", "claude-haiku-5-5"])
        self.assertEqual(exp._validate_args("tagger_cost", None), [])

    def test_args_must_be_a_list(self):
        with self.assertRaises(exp.ExperimentError):
            exp._validate_args("h14_engine_build", "--repeat 5")

    def test_llm_scripts_need_confirm(self):
        for name in ("llm_smoke",):
            with self.subTest(name=name):
                with self.assertRaises(exp.ExperimentRefused):
                    exp.validate("bench_script", {"script": name}, 60)
                with self.assertRaises(exp.ExperimentRefused):
                    exp.validate("bench_script", {"script": name, "confirm": "true"}, 60)
                self.assertEqual(exp.validate("bench_script", {"script": name, "confirm": True}, 60), 60.0)

    def test_validate_checks_args_before_start(self):
        with self.assertRaises(exp.ExperimentError):
            exp.validate("bench_script", {"script": "h14_engine_build", "args": ["--extra", "x.exe"]}, 60)
        self.assertEqual(exp.validate("bench_script", {"script": "h14_engine_build", "args": ["--repeat", "5"]}, 60),
                         60.0)

    def test_only_listed_scripts_are_runnable(self):
        scripts = exp.bench_scripts()
        self.assertTrue(set(scripts) <= set(exp.BENCH_SPECS))
        with self.assertRaises(exp.ExperimentError):
            exp.validate("bench_script", {"script": "../../evil"}, 60)

    def test_every_listed_script_accepts_out(self):
        # A script without --out overwrites the docs/bench baselines directly.
        for name, spec in exp.BENCH_SPECS.items():
            with self.subTest(name=name):
                path = exp.BENCH_DIR / f"{name}.py"
                self.assertTrue(path.exists(), path)
                self.assertTrue(spec.accepts_out)
                self.assertIn('add_argument("--out"', path.read_text(encoding="utf-8"))


class EngineBoundsTest(unittest.TestCase):
    def test_defaults_pass(self):
        for kind in ("engine_profile", "pool_shape", "hash_isolation", "drop_method"):
            with self.subTest(kind=kind):
                self.assertEqual(exp.validate(kind, {}, 60), 60.0)

    def test_oversized_params_are_rejected(self):
        bad = [
            ("pool_shape", {"sizes": [1, 200]}),
            ("pool_shape", {"sizes": [0]}),
            ("pool_shape", {"sizes": "8"}),
            ("pool_shape", {"sizes": [8], "hash_mb": 1024}),      # 8 × 1024 > 4096
            ("pool_shape", {"threads": 64}),
            ("pool_shape", {"hash_mb": 100_000}),
            ("engine_profile", {"configs": [{"threads": 64}]}),
            ("engine_profile", {"configs": [{"threads": 1, "hash_mb": 100_000}]}),
            ("engine_profile", {"configs": [{"threads": 1}] * 20}),
            ("drop_method", {"pool": 50}),
            ("hash_isolation", {"hash_mb": 100_000}),
        ]
        for kind, params in bad:
            with self.subTest(kind=kind, params=params), self.assertRaises(exp.ExperimentError):
                exp.validate(kind, params, 60)


class FakePool:
    """EnginePool stand-in. Simulates start() dying on the second engine."""

    instances: list["FakePool"] = []
    fail_start = False

    def __init__(self, name, size, *, loop, exe, threads=1, hash_mb=256):
        self.name, self.size = name, size
        self.started: list[int] = []
        self.closed = 0
        FakePool.instances.append(self)

    def start(self):
        self.started.append(1)
        if FakePool.fail_start:
            raise RuntimeError("엔진 2번 기동 실패")
        self.started.append(2)

    def close(self):
        self.closed += 1

    def pids(self):
        return []


class FakeEngines:
    loop = object()
    exe = Path("stockfish.exe")


class TempPoolTest(unittest.TestCase):
    def setUp(self):
        FakePool.instances = []
        FakePool.fail_start = False
        exp.shutdown_all()

    def test_shutdown_all_is_idempotent_when_idle(self):
        exp.shutdown_all()
        exp.shutdown_all()
        self.assertEqual(exp._TEMP_POOLS, set())
        self.assertEqual(exp._PROCS, set())

    def test_failed_start_closes_the_pool(self):
        FakePool.fail_start = True
        with mock.patch.object(temp_pools, "EnginePool", FakePool):
            with self.assertRaises(RuntimeError):
                asyncio.run(exp._open_pool(FakeEngines(), "t", 3, 1, 16))
        pool = FakePool.instances[0]
        self.assertEqual(pool.closed, 1)        # the engine that did start was closed
        self.assertEqual(exp._TEMP_POOLS, set())

    def test_open_pool_registers_until_closed(self):
        with mock.patch.object(temp_pools, "EnginePool", FakePool):
            pool = asyncio.run(exp._open_pool(FakeEngines(), "t", 2, 1, 16))
        self.assertIn(pool, exp._TEMP_POOLS)
        asyncio.run(exp._close_pool(pool))
        self.assertNotIn(pool, exp._TEMP_POOLS)
        self.assertEqual(pool.closed, 1)

    def test_shutdown_all_closes_leftover_pools_once(self):
        with mock.patch.object(temp_pools, "EnginePool", FakePool):
            pool = asyncio.run(exp._open_pool(FakeEngines(), "t", 2, 1, 16))
        exp.shutdown_all()
        exp.shutdown_all()
        self.assertEqual(pool.closed, 1)
        self.assertEqual(exp._TEMP_POOLS, set())

    def test_shutdown_all_is_bounded_when_quit_hangs(self):
        # The lifespan calls this synchronously on the event loop thread. It must not block long even if quit hangs.
        hung = FakePool("hung", 2, loop=None, exe=None)
        hung.close = lambda: time.sleep(5)
        hung.pids = lambda: [4242, 4243]
        with exp._REG_LOCK:
            exp._TEMP_POOLS.add(hung)
        killed: list[list[int]] = []
        with mock.patch.object(temp_pools, "SHUTDOWN_WAIT_S", 0.3), \
                mock.patch.object(temp_pools, "kill_pids", lambda pids: killed.append(list(pids)) or len(pids)):
            started = time.monotonic()
            exp.shutdown_all()
            elapsed = time.monotonic() - started
        self.assertLess(elapsed, 2.0)
        self.assertEqual(killed, [[4242, 4243]])     # a pool that did not close in time has its pids killed directly
        self.assertEqual(exp._TEMP_POOLS, set())

    def test_shutdown_all_cancels_running_jobs(self):
        async def scenario():
            job = exp.JOBS.create("drop_method", {}, 30)
            job.state = "running"
            job._task = asyncio.create_task(asyncio.sleep(30))
            exp.shutdown_all()
            await asyncio.sleep(0)       # the cancel passed via call_soon_threadsafe runs
            await asyncio.sleep(0)
            self.assertTrue(job.cancel_event.is_set())
            self.assertTrue(job._task.cancelled())
            job.state = "cancelled"

        asyncio.run(scenario())


class HungHandle:
    """An engine that never answers. When the watchdog kill()s it, the waiter gets EngineTerminatedError."""

    killed = False
    pid = 4242

    def __init__(self):
        self.pending: asyncio.Future | None = None
        self.game = "unset"
        self.protocol = self

    async def analyse(self, board, limit, *, multipv=None, game="unset"):
        self.game = game
        self.pending = asyncio.get_running_loop().create_future()
        return await self.pending

    def kill(self):
        self.killed = True
        if self.pending is not None and not self.pending.done():
            self.pending.set_exception(chess.engine.EngineTerminatedError("killed"))

    def _arm(self, wait_s):
        return asyncio.get_running_loop().call_later(wait_s, self.kill)


class DirectPool:
    engine_id = "fake/T1"

    def __init__(self, handle):
        self.handle = handle

    async def submit(self, make_coro):
        return await make_coro(self.handle)


class NoGameWatchdogTest(unittest.TestCase):
    def test_hung_engine_raises_instead_of_waiting_forever(self):
        # hash_isolation's game=None path must get the same watchdog as EngineHandle.analyse().
        handle = HungHandle()
        budget = SimpleNamespace(wait_s=0.05, limit=None, multipv=1)
        started = time.monotonic()
        with self.assertRaises(EngineHung):
            asyncio.run(exp._search_no_game(DirectPool(handle), chess.Board(), budget, chess.WHITE))
        self.assertLess(time.monotonic() - started, 2.0)
        self.assertIsNone(handle.game)          # game=None on purpose (hash carries over)
        self.assertTrue(handle.killed)


def _pid_alive(pid: int) -> bool:
    if sys.platform == "win32":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                             capture_output=True, timeout=10).stdout.decode("utf-8", "replace")
        return f'"{pid}"' in out
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    return True


# A parent that starts one child, prints its pid and sleeps (like a bench script that started an engine).
_PARENT = (
    "import subprocess, sys, time\n"
    "child = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
    "print(child.pid, flush=True)\n"
    "time.sleep(60)\n"
)


class TreeKillTest(unittest.TestCase):
    def test_kill_tree_takes_the_children_too(self):
        extra = {} if sys.platform == "win32" else {"start_new_session": True}
        proc = subprocess.Popen([sys.executable, "-c", _PARENT], stdout=subprocess.PIPE, **extra)
        try:
            child_pid = int(proc.stdout.readline().strip())
            self.assertTrue(_pid_alive(child_pid))
            with exp._REG_LOCK:
                exp._PROCS.add(proc)
            exp.shutdown_all()                     # kills each registered subprocess with its tree
            proc.wait(timeout=10)
            deadline = time.monotonic() + 10
            while _pid_alive(child_pid) and time.monotonic() < deadline:
                time.sleep(0.2)
            self.assertFalse(_pid_alive(child_pid), "자식(엔진 자리)이 고아로 남았다")
            self.assertEqual(exp._PROCS, set())
        finally:
            if proc.poll() is None:
                proc.kill()
            proc.stdout.close()

    def test_kill_tree_on_exited_process(self):
        proc = subprocess.Popen([sys.executable, "-c", "pass"])
        proc.wait(timeout=10)
        self.assertEqual(exp._kill_tree_sync(proc), "already_exited")


class RunRecordTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runs = self.root / "data" / "dev" / "bench_runs"
        self.runs.mkdir(parents=True)
        for name, value in (("REPO", self.root), ("RUNS_DIR", self.runs), ("PRIVATE_ROOT", self.root / "private"),
                            ("PRIVATE_BENCH", self.root / "private" / "bench"),
                            ("BENCH_DOCS", self.root / "docs" / "bench")):
            patcher = mock.patch.object(exp, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_estimate_reads_the_default_run_id_record(self):
        # A run without `run_id` writes `{script}-{job id}.run.json`.
        (self.runs / "h14_engine_build-abc123.run.json").write_text('{"seconds": 12.5, "returncode": 0}',
                                                                     encoding="utf-8")
        (self.runs / "h14_engine_build_other-x.run.json").write_text('{"seconds": 99, "returncode": 0}',
                                                                     encoding="utf-8")
        seconds, basis = exp._artifact_seconds("h14_engine_build")
        self.assertEqual(seconds, 12.5)
        self.assertIn("h14_engine_build-abc123.run.json", basis)

    def test_estimate_skips_stopped_and_failed_runs(self):
        records = [("ok", '{"seconds": 40.0, "returncode": 0, "stopped": null}'),
                   ("failed", '{"seconds": 2.0, "returncode": 1, "stopped": null}'),
                   ("cancelled", '{"seconds": 3.0, "returncode": 1, "stopped": "cancelled"}')]
        for age, (job, text) in enumerate(records):        # later entries are newer
            path = self.runs / f"h14_engine_build-{job}.run.json"
            path.write_text(text, encoding="utf-8")
            os.utime(path, (1_000_000 + age, 1_000_000 + age))
        self.assertEqual(exp._artifact_seconds("h14_engine_build")[0], 40.0)
        (self.runs / "h14_engine_build-ok.run.json").unlink()
        self.assertEqual(exp._artifact_seconds("h14_engine_build"), (None, "no previous run record"))

    def test_scalar_artifact_is_summarized(self):
        path = self.runs / "out.json"
        path.write_text("3", encoding="utf-8")
        self.assertEqual(exp._summarize_artifact(path)["top_keys"], "int")


if __name__ == "__main__":
    unittest.main()
