"""Corpus invariant checker (`python -m chess_tutor.dev.invariants --db <copy of the DB> [--sample N] [--json file]`):
what must hold across every analysed game, read from stored rows, the eval cache and cache-only fact sheets. No engine
or LLM (an uncached position is skipped and counted). Works on a private snapshot, never the live DB; no game ids on
stdout. Each invariant is a `(Corpus) -> Result` function; `blocking` ones make the exit code 1 (`docs/INVARIANTS.md`)."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable

MAX_EXAMPLES = 5


@dataclass
class Violation:
    """One violation. `public` may be printed (ply, side, scores, labels); `game_id` goes only to the private file."""

    game_id: str | None
    public: dict
    note: str = ""


@dataclass
class Result:
    checked: int = 0
    skipped: int = 0
    violations: list[Violation] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)

    def check(self, ok: bool, game_id: str | None = None, note: str = "", **public: Any) -> bool:
        """Count one checked item and record a violation when `ok` is false. Returns `ok`."""
        self.checked += 1
        if not ok:
            self.violations.append(Violation(game_id, public, note))
        return ok

    def skip(self, reason: str = "skipped", n: int = 1) -> None:
        self.skipped += n
        reasons = self.details.setdefault("skipped_by", {})
        reasons[reason] = reasons.get(reason, 0) + n

    def count(self, key: str, n: int = 1) -> None:
        self.details[key] = self.details.get(key, 0) + n


@dataclass(frozen=True)
class Invariant:
    key: str
    """Short id used in the table and `--only` (e.g. `G1`)."""
    name: str
    rationale: str
    fn: Callable[[Any], Result]
    blocking: bool = False
    group: str = ""


REGISTRY: list[Invariant] = []


def invariant(key: str, name: str, rationale: str, *, blocking: bool = False, group: str = ""):
    """Register `fn(corpus) -> Result` as an invariant."""
    def wrap(fn: Callable[[Any], Result]) -> Callable[[Any], Result]:
        REGISTRY.append(Invariant(key, name, rationale, fn, blocking, group))
        return fn
    return wrap


def load_all() -> list[Invariant]:
    """Import the invariant modules (they register themselves); return the registry in table order."""
    from . import cards, deep, games, live  # noqa: F401  (registration side effect)
    order = {"game": 0, "sign": 1, "rec": 2, "card": 3, "live": 4, "deep": 5}
    return sorted(REGISTRY, key=lambda inv: (order.get(inv.group, 9), inv.key))


__all__ = ["Violation", "Result", "Invariant", "REGISTRY", "invariant", "load_all", "MAX_EXAMPLES"]
