"""Time left for a game's base pass as a [low, high] seconds interval; pure, the caller supplies the clock.
Speed is seconds per unit weight (sqrt of piece count: searches stop at a node count, so fewer pieces run faster).
Cache hits and failed searches leave the remaining work but not the speed. None until MIN_FRESH searches span MIN_SPAN_S.
The wait since the last completion widens the interval, so a stuck search never leaves "finishing..." on screen."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

ETA_LOW = 0.8
ETA_HIGH = 1.35
MIN_FRESH = 8
MIN_SPAN_S = 2.0
RECENT = 16
WAIT_LO = 0.25
WAIT_HI = 2.0
HEARTBEAT_S = 2.0
"""After this long without a progress event, the runner sends a re-measured range."""
MIN_HI_S = 0.1
"""Minimum upper bound while searches remain. [0, 0] is used only for "all searches done"."""


def position_weight(pieces: int) -> float:
    """Piece count (kings included) to the relative cost of one search (sqrt(pieces))."""
    return math.sqrt(max(1, pieces))


@dataclass
class PassEta:
    """Search completion record of one pass. `t0` is the pass start (monotonic clock, seconds), `total_weight` the
    summed weight of the searches sent to the engine."""

    t0: float
    total: int
    """Searches sent to the engine (finished positions excluded)."""
    total_weight: float
    finished: int = 0
    finished_weight: float = 0.0
    fresh_times: list[float] = field(default_factory=list)
    """Finish times of freshly measured searches (ascending)."""
    fresh_weights: list[float] = field(default_factory=list)
    last_done: float | None = None
    """When the last search finished (cache hits and failures included)."""

    def search_done(self, t: float, cached: bool, weight: float) -> None:
        """One search finished. If `cached` (callers pass failed searches this way too), it only leaves the remaining
        work and does not count toward the speed."""
        self.finished += 1
        self.finished_weight += weight
        self.last_done = t if self.last_done is None else max(self.last_done, t)
        if not cached:
            self.fresh_times.append(t)
            self.fresh_weights.append(weight)

    def eta(self, now: float) -> list[float] | None:
        """[low, high] seconds; None with too few samples, [0, 0] when everything is done."""
        if self.total - self.finished <= 0:
            return [0.0, 0.0] if self.total > 0 else None
        fresh = len(self.fresh_times)
        if fresh < MIN_FRESH or self.fresh_times[-1] - self.fresh_times[0] < MIN_SPAN_S:
            return None
        remaining = max(0.0, self.total_weight - self.finished_weight)
        overall = max(0.0, now - self.fresh_times[0]) / max(1e-9, sum(self.fresh_weights[1:]))
        if fresh > RECENT:
            # From the finish before the last RECENT searches until now, so a stuck heavy search grows it.
            recent = max(0.0, now - self.fresh_times[-RECENT - 1]) / max(1e-9, sum(self.fresh_weights[-RECENT:]))
        else:
            recent = overall
        from_start = max(0.0, now - self.t0) / max(1e-9, sum(self.fresh_weights))
        lo = remaining * min(overall, recent) * ETA_LOW
        hi = remaining * max(overall, recent, from_start) * ETA_HIGH
        # Wait rule: every running search has run at least `wait` seconds.
        wait = max(0.0, now - (self.last_done if self.last_done is not None else self.t0))
        lo = max(lo, WAIT_LO * wait)
        hi = max(hi, WAIT_HI * wait)
        # Never [0, 0] while searches remain: that means "all done".
        hi_r = max(round(hi, 1), MIN_HI_S)
        return [min(round(lo, 1), hi_r), hi_r]


__all__ = ["ETA_HIGH", "ETA_LOW", "HEARTBEAT_S", "MIN_FRESH", "MIN_HI_S", "MIN_SPAN_S", "PassEta", "RECENT", "WAIT_HI", "WAIT_LO",
           "position_weight"]
