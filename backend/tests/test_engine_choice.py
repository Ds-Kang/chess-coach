"""Settings › Engine: stored choice, path validation, startup fallbacks, the `GET /api/settings` engine view, UCI handshake.

No real engine runs; the handshake tests use a tiny fake UCI script.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import chess.engine

from tests.api_harness import BASE_URL, FakeEngines, fresh_settings, patch_engines
from tests.engine_fakes import temp_file

from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor import app_settings  # noqa: E402
from chess_tutor.analysis import engine_loop  # noqa: E402
from chess_tutor.analysis.engine_loop import Engines  # noqa: E402
from chess_tutor.analysis.engine_probe import ProbeError, probe_engine  # noqa: E402
from chess_tutor.api import settings as settings_api  # noqa: E402
from chess_tutor.api.app import create_app  # noqa: E402
from chess_tutor.locales import message  # noqa: E402

CLEAN_ENV = {"LLM_PROVIDER": "ollama", "LLM_MODEL": ""}

FAKE_UCI = r'''
import sys
for raw in sys.stdin:
    line = raw.strip()
    if line == "uci":
        print("id name Fake 1.0")
        print("id author nobody")
        print("uciok", flush=True)
    elif line == "isready":
        print("readyok", flush=True)
    elif line == "quit":
        break
'''

SILENT = r'''
import sys
for raw in sys.stdin:
    pass
'''

EXITS = "import sys; sys.exit(3)\n"


class RunningEngines(FakeEngines):
    """`FakeEngines` with what the settings view reads from the running engines."""

    def __init__(self, exe: Path, *, custom: bool, name: str | None = "Stockfish 17") -> None:
        super().__init__()
        self.exe = exe
        self.custom = custom
        self.name = name


class EngineSettingsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()
        self.bundled = temp_file(self, "stockfish.exe", "")
        self.mine = temp_file(self, "my-engine.exe", "")
        self.start_kwargs: dict = {}
        engines = RunningEngines(self.bundled, custom=False)

        def start(**kwargs):
            self.start_kwargs = kwargs
            return engines

        for patcher in (mock.patch.object(Engines, "start", new=staticmethod(start)),
                        mock.patch.dict(os.environ, CLEAN_ENV),
                        mock.patch("chess_tutor.app_settings.load_env"),
                        mock.patch("chess_tutor.api.settings.load_env")):
            self.enterContext(patcher)

    def client(self) -> TestClient:
        return self.enterContext(TestClient(create_app(self.settings), base_url=BASE_URL))

    def test_default_is_the_bundled_engine(self) -> None:
        view = self.client().get("/api/settings").json()["engine"]
        self.assertEqual(view, {"path": None,
                                "active": {"path": str(self.bundled), "name": "Stockfish 17", "custom": False},
                                "restart_needed": False, "fallback": False})
        self.assertIsNone(self.start_kwargs["engine_path"])

    def test_saving_a_path_persists_and_needs_a_restart(self) -> None:
        c = self.client()
        view = c.post("/api/settings", json={"engine_path": f'  "{self.mine}"  '}).json()["engine"]
        self.assertEqual((view["path"], view["restart_needed"]), (str(self.mine), True))
        self.assertFalse(view["active"]["custom"])           # the running engine does not change (no hot swap)
        stored = json.loads(app_settings.settings_path().read_text(encoding="utf-8"))
        self.assertEqual(stored["engine_path"], str(self.mine))
        # Other changes keep it; absent means unchanged.
        self.assertEqual(c.post("/api/settings", json={"auto_sync": False}).json()["engine"]["path"], str(self.mine))
        # null goes back to the bundled engine, which is what this server runs: no restart needed.
        back = c.post("/api/settings", json={"engine_path": None}).json()["engine"]
        self.assertEqual((back["path"], back["restart_needed"]), (None, False))

    def test_startup_reads_the_saved_choice(self) -> None:
        app_settings.update(engine_path=str(self.mine))
        mine = RunningEngines(self.mine, custom=True, name="Fake 1.0")
        with mock.patch.object(Engines, "start", new=staticmethod(lambda **kw: mine)):
            view = self.client().get("/api/settings").json()["engine"]
        self.assertEqual(view, {"path": str(self.mine),
                                "active": {"path": str(self.mine), "name": "Fake 1.0", "custom": True},
                                "restart_needed": False, "fallback": False})

    def test_startup_passes_the_saved_path_and_reports_a_fallback(self) -> None:
        app_settings.update(engine_path=str(self.mine))
        c = self.client()
        view = c.get("/api/settings").json()["engine"]
        self.assertEqual(self.start_kwargs["engine_path"], str(self.mine))
        # The fake started the bundled engine although a custom one was saved: a fallback, not a pending restart.
        self.assertEqual((view["restart_needed"], view["fallback"]), (False, True))
        # Another path: the fallback note no longer applies, the new choice waits for a restart.
        other = temp_file(self, "other.exe", "")
        view = c.post("/api/settings", json={"engine_path": str(other)}).json()["engine"]
        self.assertEqual((view["restart_needed"], view["fallback"]), (True, False))
        # Back to bundled: that is what already runs, so there is nothing to restart for.
        view = c.post("/api/settings", json={"engine_path": None}).json()["engine"]
        self.assertEqual((view["restart_needed"], view["fallback"]), (False, False))

    def test_a_running_custom_engine_reset_needs_a_restart(self) -> None:
        app_settings.update(engine_path=str(self.mine))
        mine = RunningEngines(self.mine, custom=True, name="Fake 1.0")
        with mock.patch.object(Engines, "start", new=staticmethod(lambda **kw: mine)):
            c = self.client()
            view = c.post("/api/settings", json={"engine_path": None}).json()["engine"]
        self.assertEqual((view["path"], view["restart_needed"], view["fallback"]), (None, True, False))
        self.assertTrue(view["active"]["custom"])

    def test_no_engines_means_no_active_engine(self) -> None:
        with patch_engines(None), self.assertLogs("chess_tutor.api.app", logging.ERROR):
            view = self.client().get("/api/settings").json()["engine"]
        self.assertEqual((view["active"], view["fallback"]), (None, False))

    def test_bad_paths_are_400_with_a_message(self) -> None:
        c = self.client()
        cases = {"engine.exe": "relative", "": "relative", "   ": "relative",
                 str(self.mine.with_name("missing.exe")): "missing", str(self.mine.parent): "missing"}
        for raw, variant in cases.items():
            with self.subTest(raw=raw):
                r = c.post("/api/settings", json={"engine_path": raw})
                self.assertEqual((r.status_code, r.json()["code"]), (400, "bad_engine_path"))
                self.assertEqual(r.json()["message"], message(f"error.bad_engine_path.{variant}"))
        self.assertIsNone(c.get("/api/settings").json()["engine"]["path"])

    def test_stored_file_is_sanitised(self) -> None:
        for raw in ("engine.exe", 42, "", ["C:/x.exe"]):
            with self.subTest(raw=raw):
                app_settings.settings_path().write_text(json.dumps({"engine_path": raw}), encoding="utf-8")
                self.assertIsNone(app_settings.load()["engine_path"])
        # A saved absolute path survives even when the file is gone for now (the startup falls back instead).
        gone = str(self.mine.with_name("gone.exe"))
        app_settings.settings_path().write_text(json.dumps({"engine_path": gone}), encoding="utf-8")
        self.assertEqual(app_settings.load()["engine_path"], gone)

    def test_engine_test_reports_the_handshake(self) -> None:
        c = self.client()
        with mock.patch.object(settings_api, "probe_engine", return_value="Fake 1.0") as probe:
            r = c.post("/api/settings/engine/test", json={"path": str(self.mine)}).json()
        self.assertEqual(r, {"ok": True, "name": "Fake 1.0", "message": message("engine.test.ok", name="Fake 1.0")})
        self.assertEqual(probe.call_args.args, (str(self.mine),))
        with mock.patch.object(settings_api, "probe_engine", return_value=None):
            r = c.post("/api/settings/engine/test", json={"path": str(self.mine)}).json()
        self.assertEqual((r["ok"], r["name"], r["message"]), (True, None, message("engine.test.ok_unnamed")))

    def test_engine_test_failures(self) -> None:
        c = self.client()
        cases = [(ProbeError("timeout"), message("engine.test.timeout", seconds="5")),
                 (ProbeError("spawn", "Access is denied"), message("engine.test.spawn", detail="Access is denied")),
                 (ProbeError("not_uci", "EngineTerminatedError"), message("engine.test.not_uci"))]
        for error, text in cases:
            with self.subTest(reason=error.reason), \
                    mock.patch.object(settings_api, "probe_engine", side_effect=error):
                r = c.post("/api/settings/engine/test", json={"path": str(self.mine)}).json()
                self.assertEqual(r, {"ok": False, "name": None, "message": text})
        with mock.patch.object(settings_api, "probe_engine") as probe:
            r = c.post("/api/settings/engine/test", json={"path": "engine.exe"}).json()
        probe.assert_not_called()
        self.assertEqual(r, {"ok": False, "name": None, "message": message("error.bad_engine_path.relative")})
        self.assertIsNone(c.get("/api/settings").json()["engine"]["path"])


class StartupSelectionTest(unittest.TestCase):
    """`Engines.start` picks the engine; `_launch` (the pools) is faked."""

    def setUp(self) -> None:
        self.bundled = temp_file(self, "stockfish.exe", "")
        self.mine = temp_file(self, "my-engine.exe", "")
        self.launched: list[tuple[Path, bool]] = []
        self.fail: set[Path] = set()

        def launch(exe, *, custom, **_kwargs):
            self.launched.append((exe, custom))
            if exe in self.fail:
                raise chess.engine.EngineTerminatedError("fake: not an engine")
            return RunningEngines(exe, custom=custom)

        for patcher in (mock.patch.object(Engines, "_launch", new=staticmethod(launch)),
                        mock.patch.object(engine_loop, "find_engine", return_value=self.bundled)):
            self.enterContext(patcher)

    def test_no_choice_uses_the_bundled_engine(self) -> None:
        Engines.start(engine_path=None)
        self.assertEqual(self.launched, [(self.bundled, False)])

    def test_an_existing_file_is_used(self) -> None:
        engines = Engines.start(engine_path=str(self.mine))
        self.assertEqual(self.launched, [(self.mine, True)])
        self.assertTrue(engines.custom)

    def test_missing_or_relative_falls_back_with_a_log(self) -> None:
        for path in (str(self.mine.with_name("gone.exe")), "engine.exe", str(self.mine.parent)):
            with self.subTest(path=path):
                self.launched.clear()
                with self.assertLogs(engine_loop.log, logging.WARNING) as logs:
                    Engines.start(engine_path=path)
                self.assertEqual(self.launched, [(self.bundled, False)])
                self.assertIn("Using the bundled engine", logs.output[0])

    def test_an_engine_that_does_not_start_falls_back(self) -> None:
        self.fail.add(self.mine)
        with self.assertLogs(engine_loop.log, logging.ERROR) as logs:
            engines = Engines.start(engine_path=str(self.mine))
        self.assertEqual(self.launched, [(self.mine, True), (self.bundled, False)])
        self.assertFalse(engines.custom)
        self.assertIn("did not start", logs.output[0])

    def test_a_failing_bundled_engine_still_raises(self) -> None:
        self.fail.add(self.bundled)
        with self.assertRaises(chess.engine.EngineTerminatedError):
            Engines.start(engine_path=None)


class EngineNameTest(unittest.TestCase):
    def test_name_comes_from_the_handshake(self) -> None:
        pool = engine_loop.EnginePool.__new__(engine_loop.EnginePool)
        pool._handles = [mock.Mock(protocol=mock.Mock(id={})), mock.Mock(protocol=mock.Mock(id={"name": " SF 17 "}))]
        self.assertEqual(pool.engine_name, "SF 17")
        pool._handles = []
        self.assertIsNone(pool.engine_name)


class ProbeEngineTest(unittest.TestCase):
    """A real handshake against a tiny Python script — never a real engine."""

    def setUp(self) -> None:
        self.pairs: list = []
        original = chess.engine.UciProtocol.popen.__func__

        async def spy(cls, command, **kwargs):
            pair = await original(cls, command, **kwargs)
            self.pairs.append(pair)
            return pair

        self.enterContext(mock.patch.object(chess.engine.UciProtocol, "popen", classmethod(spy)))

    def command(self, source: str) -> list[str]:
        return [sys.executable, "-u", str(temp_file(self, "fake_uci.py", source))]

    def assert_process_gone(self) -> None:
        self.assertEqual(len(self.pairs), 1)
        transport, protocol = self.pairs[0]
        self.assertTrue(protocol.returncode.done())
        self.assertIsNotNone(transport.get_returncode())

    def test_handshake_returns_the_name_and_quits(self) -> None:
        self.assertEqual(probe_engine(self.command(FAKE_UCI), timeout=10), "Fake 1.0")
        self.assert_process_gone()

    def test_timeout_kills_the_process(self) -> None:
        with self.assertRaises(ProbeError) as ctx:
            probe_engine(self.command(SILENT), timeout=0.5)
        self.assertEqual(ctx.exception.reason, "timeout")
        self.assert_process_gone()

    def test_exiting_early_is_not_uci(self) -> None:
        with self.assertRaises(ProbeError) as ctx:
            probe_engine(self.command(EXITS), timeout=10)
        self.assertEqual(ctx.exception.reason, "not_uci")
        self.assert_process_gone()

    def test_a_file_that_cannot_run(self) -> None:
        with self.assertRaises(ProbeError) as ctx:
            probe_engine(str(Path(tempfile.gettempdir()) / "no-such-engine-168.exe"), timeout=1)
        self.assertEqual(ctx.exception.reason, "spawn")
        self.assertEqual(self.pairs, [])


if __name__ == "__main__":
    unittest.main()
