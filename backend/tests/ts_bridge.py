"""Runs Node helper scripts for the tests that compare Python with the real frontend TS. A helper, not a test (its name
does not start with `test_`)."""
from __future__ import annotations

import json
import shutil
import subprocess
import unittest
from pathlib import Path

from tests import SUITE_LOCALE

REPO = Path(__file__).resolve().parents[2]
HARNESS = Path(__file__).with_name("ts_harness.mjs")
# Only materialDiff calls chess.js (npm package). A Python-only checkout (no frontend/node_modules) skips just that.
CHESS_JS = REPO / "frontend" / "node_modules" / "chess.js" / "package.json"


def run_node(script: Path, *args: str, stdin: str | None = None, no_node: str = "node is not installed") -> dict:
    """Runs `script` with Node and returns its JSON output. Skips the test without node or when the script reports
    `__skip` (a Node without module hooks, no TypeScript)."""
    node = shutil.which("node")
    if node is None:
        raise unittest.SkipTest(no_node)
    proc = subprocess.run([node, "--no-warnings", str(script), *args], input=stdin, capture_output=True, text=True,
                          encoding="utf-8", timeout=120)
    if proc.returncode != 0:
        raise AssertionError(proc.stderr[-2000:])
    out = json.loads(proc.stdout)
    if "__skip" in out:
        raise unittest.SkipTest(out["__skip"])
    return out


def run_harness(calls: list[dict], locale: str | None = SUITE_LOCALE) -> dict:
    """Runs the real TS functions listed in `calls` through `ts_harness.mjs`, with the `locale` frontend pack (the
    suite's, like the backend); `None` keeps the pack `i18n/pack.ts` names, the build's default."""
    args = () if locale is None else (f"--locale={locale}",)
    return run_node(HARNESS, *args, stdin=json.dumps(calls), no_node="node 가 없다")
