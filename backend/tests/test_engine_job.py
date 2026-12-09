"""Windows Job Object (KILL_ON_JOB_CLOSE) regression tests, with sleeping Python children instead of engines.

Children put into the module-wide job die with the test process; that is the behaviour under test.
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from unittest import mock

from chess_tutor.analysis import winjob

SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


@unittest.skipUnless(sys.platform == "win32", "윈도우 전용")
class JobObjectTest(unittest.TestCase):
    def spawn(self) -> subprocess.Popen:
        child = subprocess.Popen(SLEEPER)

        def reap() -> None:
            if child.poll() is None:
                child.kill()
            child.wait(timeout=5)

        self.addCleanup(reap)
        return child

    def test_child_dies_when_job_handle_closes(self):
        """Simulates the server process dying (= the job handle closing) by closing the handle directly."""
        job = winjob._make_kill_on_close_job()
        child = self.spawn()
        winjob._assign_to_job(job, child.pid)
        self.assertIsNone(child.poll())
        winjob._kernel32().CloseHandle(job)
        child.wait(timeout=5)
        self.assertIsNotNone(child.returncode)

    def test_bind_to_server_lifetime(self):
        child = self.spawn()
        self.assertTrue(winjob.bind_to_server_lifetime(child.pid))
        self.assertIsNone(child.poll())                  # only assigns it; the child must stay alive.

    def test_failure_is_only_a_warning(self):
        child = self.spawn()
        with mock.patch.object(winjob, "_assign_to_job", side_effect=OSError("denied")), \
                self.assertLogs(winjob.__name__, level="WARNING"):
            self.assertFalse(winjob.bind_to_server_lifetime(child.pid))
        self.assertFalse(winjob.bind_to_server_lifetime(None))


if __name__ == "__main__":
    unittest.main()
