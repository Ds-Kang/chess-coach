"""Size report and pruning for the engine cache (`evals`); the app itself never deletes from it.

    python -m chess_tutor.dev.evals_cache report --db PATH
    python -m chess_tutor.dev.evals_cache prune --db PATH [--engine ID ...] [--suspect] [--apply] [--vacuum]

`report` opens the file read-only. `prune` only lists what it would delete unless `--apply` is given; then it first
copies the whole DB next to it with the SQLite backup API and deletes in one transaction. It deletes only rows the app
cannot read: budget keys that no named budget produces with any MultiPV the API accepts, and engine ids of a pool the
app never runs (Threads other than 1). `--engine` also drops a whole engine id, e.g. after switching engines for good.

`report` also lists suspect rows: readable rows whose stored nodes/depth do not fit their budget key (a truncated
search, or a search of another mode stored under that key). `prune --suspect` drops them too, so they are searched
again on the next lookup.
"""
from __future__ import annotations

import argparse
import dataclasses
import functools
import sqlite3
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TextIO

from ..analysis.cache import _short_of_budget
from ..analysis.engine_loop import BUDGETS, Budget
from ..api.deps import MAX_MULTIPV

PAYLOAD_BYTES = ("LENGTH(pos_key) + LENGTH(engine_id) + LENGTH(budget_key) + LENGTH(root_moves_key) "
                 "+ LENGTH(multipv_json)")
"""Text bytes of a row, without SQLite's row and index overhead."""

NODE_OVERSHOOT = 1.02
"""A complete node search ends at most 0.3 % above its node budget (measured); more means another mode's search."""

SUSPECT_EXAMPLES = 5


@functools.cache
def readable_budgets() -> dict[str, Budget]:
    """Every budget `api.deps.budget_for` can build, by key: each named budget with each MultiPV override."""
    variants = (dataclasses.replace(budget, multipv=n) for budget in BUDGETS.values()
                for n in range(1, MAX_MULTIPV + 1))
    return {budget.key: budget for budget in variants}


def readable_engine(engine_id: str) -> bool:
    """App pools always run Threads=1 (`engine_loop.pool_engine_id`: `<fingerprint>/T1[/H<mb>]`)."""
    parts = engine_id.split("/")
    return len(parts) >= 2 and parts[1] == "T1"


def suspect_reason(budget: Budget, nodes: int | None, depth: int | None) -> str | None:
    """Why a row's nodes/depth do not fit `budget`; None when they do or are not stored."""
    if _short_of_budget(budget, depth, nodes):
        return "truncated"
    if budget.nodes is not None and nodes is not None and nodes > budget.nodes * NODE_OVERSHOOT:
        return "other mode"
    if budget.depth is not None and depth is not None and depth > budget.depth:
        return "other mode"
    return None


@dataclass(frozen=True)
class Group:
    engine_id: str
    budget_key: str
    rows: int
    payload: int
    newest: int | None

    def drop_reason(self, drop_engines: frozenset[str]) -> str | None:
        """Why the app cannot read these rows (or why the user dropped them); None keeps them."""
        if self.engine_id in drop_engines:
            return "engine dropped by --engine"
        if not readable_engine(self.engine_id):
            return "engine never run by the app"
        if self.budget_key not in readable_budgets():
            return "budget key no setting produces"
        return None


@dataclass(frozen=True)
class Suspect:
    rowid: int
    budget_key: str
    nodes: int | None
    depth: int | None
    reason: str


def groups(conn: sqlite3.Connection) -> list[Group]:
    return [Group(*row) for row in conn.execute(
        f"SELECT engine_id, budget_key, COUNT(*), COALESCE(SUM({PAYLOAD_BYTES}), 0), MAX(created_at) FROM evals "
        "GROUP BY engine_id, budget_key ORDER BY engine_id, COUNT(*) DESC")]


def suspects(conn: sqlite3.Connection, drop_engines: frozenset[str]) -> list[Suspect]:
    """Rows of the kept groups whose nodes/depth do not fit their budget key."""
    budgets = readable_budgets()
    marks = ",".join("?" * len(budgets))
    out = []
    for rowid, engine_id, key, nodes, depth in conn.execute(
            f"SELECT rowid, engine_id, budget_key, nodes, depth FROM evals WHERE budget_key IN ({marks})",
            tuple(budgets)):
        if engine_id in drop_engines or not readable_engine(engine_id):
            continue
        reason = suspect_reason(budgets[key], nodes, depth)
        if reason:
            out.append(Suspect(rowid, key, nodes, depth, reason))
    return out


@dataclass(frozen=True)
class Plan:
    groups: list[Group]
    suspects: list[Suspect]


def _open_ro(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)


def _kb(n: int) -> str:
    return f"{n / 1024:,.0f} KB"


def _day(epoch: int | None) -> str:
    return time.strftime("%Y-%m-%d", time.localtime(epoch)) if epoch else "-"


def _file_bytes(path: Path) -> int:
    return sum(p.stat().st_size for p in (path, Path(f"{path}-wal")) if p.exists())


def report(path: Path, out: TextIO = sys.stdout, *, drop_engines: frozenset[str] = frozenset()) -> Plan:
    """Print rows and payload per engine id and budget key, then the suspect rows (no positions); read-only."""
    conn = _open_ro(path)
    try:
        found = groups(conn)
        suspect = suspects(conn, drop_engines)
    finally:
        conn.close()
    print(f"DB file: {_kb(_file_bytes(path))} (with the WAL file)", file=out)
    print(f"{'engine_id':24} {'budget_key':22} {'rows':>7} {'payload':>10} {'newest':>10}  status", file=out)
    for g in found:
        reason = g.drop_reason(drop_engines)
        print(f"{g.engine_id:24} {g.budget_key:22} {g.rows:7d} {_kb(g.payload):>10} {_day(g.newest):>10}  "
              f"{reason or 'readable'}", file=out)
    dropped = [g for g in found if g.drop_reason(drop_engines)]
    print(f"total: {sum(g.rows for g in found)} rows, {_kb(sum(g.payload for g in found))}; "
          f"prunable: {sum(g.rows for g in dropped)} rows, {_kb(sum(g.payload for g in dropped))}", file=out)
    print(f"suspect rows (nodes/depth do not fit the budget key): {len(suspect)}", file=out)
    for (key, reason), count in sorted(Counter((s.budget_key, s.reason) for s in suspect).items()):
        examples = [f"nodes={s.nodes} depth={s.depth}" for s in suspect
                    if (s.budget_key, s.reason) == (key, reason)][:SUSPECT_EXAMPLES]
        print(f"  {key:22} {reason:10} {count:6d}  e.g. {'; '.join(examples)}", file=out)
    return Plan(dropped, suspect)


def backup_path(path: Path) -> Path:
    stamp = time.strftime("%Y%m%d-%H%M%S")
    return path.with_name(f"{path.stem}.before-evals-prune-{stamp}{path.suffix}")


def backup(path: Path) -> Path:
    """A full copy of the DB next to it (SQLite backup API: consistent even while the app writes)."""
    dst_path = backup_path(path)
    if dst_path.exists():
        raise FileExistsError(str(dst_path))
    src = _open_ro(path)
    try:
        dst = sqlite3.connect(str(dst_path))
        try:
            src.backup(dst)
        finally:
            dst.close()
    finally:
        src.close()
    return dst_path


def prune(path: Path, out: TextIO = sys.stdout, *, drop_engines: frozenset[str] = frozenset(),
          suspect: bool = False, apply: bool = False, vacuum: bool = False) -> int:
    """Rows deleted (0 in a dry run). The plan is listed by `report`; deletion re-reads it inside the write lock."""
    plan = report(path, out, drop_engines=drop_engines)
    if not apply:
        print("dry run: nothing deleted (pass --apply to delete after a backup)", file=out)
        return 0
    if not plan.groups and not (suspect and plan.suspects):
        print("nothing to delete", file=out)
        return 0
    print(f"backup: {backup(path)}", file=out)
    conn = sqlite3.connect(str(path), timeout=5.0)
    try:
        conn.execute("BEGIN IMMEDIATE")
        deleted = 0
        if suspect:
            deleted += conn.executemany("DELETE FROM evals WHERE rowid=?",
                                        [(s.rowid,) for s in suspects(conn, drop_engines)]).rowcount
        for g in groups(conn):
            if g.drop_reason(drop_engines):
                deleted += conn.execute("DELETE FROM evals WHERE engine_id=? AND budget_key=?",
                                        (g.engine_id, g.budget_key)).rowcount
        conn.commit()
        if vacuum:
            conn.execute("VACUUM")
    finally:
        conn.close()
    print(f"deleted {deleted} rows" + (f"; DB file now {_kb(_file_bytes(path))}" if vacuum else ""), file=out)
    return deleted


def _parse(argv: list[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(prog="python -m chess_tutor.dev.evals_cache", description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    for name, help_ in (("report", "rows and payload per engine id and budget key, suspect rows (read-only)"),
                        ("prune", "delete rows the app cannot read (dry run unless --apply)")):
        cmd = sub.add_parser(name, help=help_)
        cmd.add_argument("--db", required=True, type=Path, help="the SQLite file")
        cmd.add_argument("--engine", action="append", default=[], metavar="ENGINE_ID",
                         help="also treat this engine id as unused (repeatable)")
        if name == "prune":
            cmd.add_argument("--suspect", action="store_true", help="also delete the suspect rows")
            cmd.add_argument("--apply", action="store_true", help="back up the DB, then delete")
            cmd.add_argument("--vacuum", action="store_true", help="with --apply: shrink the file afterwards")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None, out: TextIO = sys.stdout) -> int:
    args = _parse(argv)
    if not args.db.is_file():
        print(f"not found: {args.db}", file=sys.stderr)
        return 2
    drop_engines = frozenset(args.engine)
    try:
        if args.command == "report":
            report(args.db, out, drop_engines=drop_engines)
        else:
            prune(args.db, out, drop_engines=drop_engines, suspect=args.suspect, apply=args.apply,
                  vacuum=args.vacuum)
    except sqlite3.Error as exc:
        print(f"SQLite error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
