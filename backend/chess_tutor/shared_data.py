"""Reads the repo root's `shared/*.json` (tables both frontend and backend read); **must work without them**: the exe does not ship `shared/`.
Judgement-rule values are Python constants (`severity.THRESHOLDS`) and the JSON is a copy; `llm_ttft_ms` is read from JSON but callers hold the default (7500). `tests/test_shared_parity.py` checks both.
Functions never raise: a missing or broken file gives None or the caller's default. No caching, so JSON edits show at once."""
from __future__ import annotations

import json
from typing import Any

from . import config


def load_shared_json(name: str) -> dict | None:
    """`<repo root>/shared/<name>.json` as a dict. None if missing, broken or not a dict (the exe folder has none)."""
    try:
        raw: Any = json.loads((config.REPO_ROOT / "shared" / f"{name}.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - the server must run without the tables
        return None
    return raw if isinstance(raw, dict) else None


def ux_budget_ms(key: str, default: int) -> int:
    """An int from `shared/ux_budget.json`. `default` if the file or key is missing or not a number."""
    raw = load_shared_json("ux_budget")
    if raw is None:
        return default
    try:
        return int(raw.get(key, default))
    except Exception:  # noqa: BLE001 - callers must keep running on an odd value
        return default


__all__ = ["load_shared_json", "ux_budget_ms"]
