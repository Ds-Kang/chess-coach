"""Fact-sheet lint (checks contract section 5 invariants). `GET /api/dev/factsheet` returns it with the sheet.

A pure function independent of FastAPI, so it lives outside the router (`api/dev.py`).
"""
from __future__ import annotations

from typing import Any

from ..analysis.factsheet import SCHEMA

_TOP_KEYS = ("schema", "context", "engine", "threats", "depth_width", "features",
             "tactics", "positional", "principles", "engine_plan", "notes", "counterfactual", "coverage")


def _null_paths(node: Any, prefix: str = "", out: list[str] | None = None, depth: int = 0) -> list[str]:
    if out is None:
        out = []
    if depth > 4:
        return out
    if isinstance(node, dict):
        for key, value in node.items():
            path = f"{prefix}.{key}" if prefix else str(key)
            if value is None:
                out.append(path)
            else:
                _null_paths(value, path, out, depth + 1)
    return out


# Only paths where "arrays are never null, always []" (contract section 5) surely applies.
# Widening this without evidence makes the lint lie, and then nobody reads it.
_ARRAY_PATHS = ("engine.multipv", "features.delta", "coverage.not_computed", "tactics.pins", "tactics.mate_threats",
                "positional.items")


def _dig(sheet: dict, path: str) -> tuple[bool, Any]:
    node: Any = sheet
    for part in path.split("."):
        if not isinstance(node, dict) or part not in node:
            return False, None
        node = node[part]
    return True, node


def lint_factsheet(sheet: dict) -> dict:
    """Check the contract section 5 invariants, split into `error` and `warn`.

    A fact sheet built from a bare FEN without game context naturally has nulls like `context.game_id`; counting them
    as errors would bury the lint in noise. Only what the contract pins down is an error: schema name, top-level keys,
    "arrays are [] not null".
    """
    issues: list[dict] = []

    def add(severity: str, kind: str, path: str, detail: str, **extra) -> None:
        issues.append({"severity": severity, "kind": kind, "path": path,
                       "detail": detail, **extra})

    if not isinstance(sheet, dict):
        return {"ok": False, "errors": 1, "warnings": 0,
                "issues": [{"severity": "error", "kind": "shape", "path": "",
                            "detail": "The fact sheet is not an object."}],
                "null_paths": [], "not_computed": []}

    schema = sheet.get("schema")
    if schema != SCHEMA:
        add("error", "schema", "schema", f"The schema is not {SCHEMA}: {schema!r}")
    for key in _TOP_KEYS:
        if key not in sheet:
            add("error", "missing_key", key, f"Missing top-level key: {key}")

    coverage = sheet.get("coverage") or {}
    not_computed = list(coverage.get("not_computed") or [])

    for path in _ARRAY_PATHS:
        present, value = _dig(sheet, path)
        if not present:
            add("error", "missing_key", path, f"Missing key: {path}")
        elif not isinstance(value, list):
            add("error", "array_null", path,
                f"Should be an array but is {type(value).__name__}. Missing means [], not null.")
        elif path == "engine.multipv" and not value:
            add("warn", "empty", path, "engine.multipv is empty. No engine result came in.")

    nulls = _null_paths(sheet)
    uncovered = [p for p in nulls
                 if not any(p == nc or p.startswith(nc + ".") or nc.startswith(p + ".")
                            for nc in not_computed)]
    if uncovered:
        add("warn", "null_uncovered", "",
            f"{len(uncovered)} nulls are not in coverage.not_computed. "
            "That is normal when no context (game, clock, opening) is passed.",
            paths=uncovered)

    engine = sheet.get("engine") or {}
    if engine.get("exact") is False:
        add("warn", "exact", "engine.exact",
            "exact=false. The time cap hit or a bound remained — this result is not stored in the cache.")

    for path in ("threats.before_my_move", "threats.after_best", "threats.after_played"):
        present, _ = _dig(sheet, path)
        if not present:
            add("warn", "missing_key", path, f"Missing threat-probe key: {path}")

    errors = sum(1 for i in issues if i["severity"] == "error")
    return {
        "ok": errors == 0,
        "errors": errors,
        "warnings": len(issues) - errors,
        "issues": issues,
        "null_paths": nulls,
        "not_computed": not_computed,
        "checked": "schema name · 13 top-level keys · 6 arrays (no null) · null coverage · exact · threat-probe keys",
    }


__all__ = ["lint_factsheet"]
