"""Time left for a game's base pass: `jobs/eta.py`'s throughput estimate, and whether the runner puts `eta_s` on every progress event.

Simulated pass: N engines take searches in FIFO order; ply i ends when searches i and i+1 are both done. Cached searches
end at once. At 25/50/75% the shown interval is compared with the real time left.
"""
from __future__ import annotations

import tests.api_harness  # noqa: F401,I001 - sets up the temp DB environment before importing the runner

import asyncio
import heapq
import random
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from chess_tutor.analysis import cache
from chess_tutor.importers import import_pgn
from chess_tutor.gamedb import fetch_game_row
from chess_tutor.importers import plies_of
from chess_tutor.jobs import eta as eta_mod
from chess_tutor.jobs import runner as runner_mod
from chess_tutor.jobs.eta import PassEta, position_weight
from chess_tutor.jobs.runner import JobRunner
from tests.api_harness import SCHOLAR, FakeEngines, fresh_settings, ring_events
from tests.ts_bridge import run_harness


def handle_plies(game_id: str) -> int:
    return len(plies_of(fetch_game_row(game_id)))


def simulate(durations: list[float], cached: list[bool], engines: int = 4, startup: float = 0.0):
    """Search and ply finish times. Cache hits at 0 s, the rest by N engines in order (from `startup` s on)."""
    finish = [0.0] * len(durations)
    free = [startup] * engines
    heapq.heapify(free)
    for k, d in enumerate(durations):
        if cached[k]:
            continue
        start = heapq.heappop(free)
        finish[k] = start + d
        heapq.heappush(free, finish[k])
    plies = sorted(max(finish[i], finish[i + 1]) for i in range(len(durations) - 1))
    return finish, plies


def shown_at(durations, cached, fraction, weights=None, engines=4, startup=0.0):
    """(server range, actual remaining time, naive range) at ply `fraction` (the moment that ply finished)."""
    weights = weights or [1.0] * len(durations)
    finish, plies = simulate(durations, cached, engines, startup)
    total = len(plies)
    done = max(1, round(total * fraction))
    now = plies[done - 1]
    tracker = PassEta(t0=0.0, total=len(durations), total_weight=sum(weights))
    for k in sorted(range(len(durations)), key=lambda k: finish[k]):
        if finish[k] <= now:
            tracker.search_done(finish[k], cached[k], weights[k])
    actual = plies[-1] - now
    # The naive range reads `seconds` (cumulative elapsed) as a per-position time: remaining × [median, p95].
    seconds = sorted(plies[:done])
    median = seconds[round((len(seconds) - 1) * 0.5)]
    p95 = seconds[round((len(seconds) - 1) * 0.95)]
    naive = [(total - done) * median, (total - done) * p95]
    return tracker.eta(now), actual, naive


def jittered(base: list[float], seed: int, sigma: float = 0.3) -> list[float]:
    rng = random.Random(seed)
    return [b * rng.lognormvariate(0, sigma) for b in base]


def endgame_game(n: int = 161) -> list[int]:
    """A game starting with 32 pieces and down to 3–6 near the end (like a 160-ply blitz game)."""
    return [max(3, round(32 - 29 * (k / (n - 1)) ** 0.8)) for k in range(n)]


def inside(rng, value, slack=0.5):
    return rng is not None and rng[0] - slack <= value <= rng[1] + slack


class PassEtaTest(unittest.TestCase):
    def test_needs_eight_fresh_searches(self):
        t = PassEta(t0=0.0, total=20, total_weight=20.0)
        self.assertIsNone(t.eta(1.0))
        t.search_done(0.0, cached=True, weight=1.0)
        t.search_done(0.0, cached=True, weight=1.0)
        for k in range(7):
            t.search_done(0.5 + 0.5 * k, cached=False, weight=1.0)
        self.assertIsNone(t.eta(3.5))              # only seven fresh measurements (cache hits do not count)
        t.search_done(4.0, cached=False, weight=1.0)
        # Per unit weight (4.0 − 0.5) / 7 = 0.5 s, remaining weight 20 − 10 = 10.
        self.assertEqual(t.eta(4.0), [round(10 * 0.5 * 0.8, 1), round(10 * 0.5 * 1.35, 1)])

    def test_remaining_work_is_weighted(self):
        """Remaining work is the summed weight of the searches left: heavy ones take longer at the same count."""
        light = PassEta(t0=0.0, total=11, total_weight=8 * 2.0 + 3 * 1.0)
        heavy = PassEta(t0=0.0, total=11, total_weight=8 * 2.0 + 3 * 4.0)
        for t in (light, heavy):
            for k in range(8):
                t.search_done(1.0 + k, cached=False, weight=2.0)
        self.assertEqual(light.eta(8.0), [round(3 * 0.5 * 0.8, 1), round(3 * 0.5 * 1.35, 1)])
        self.assertEqual(heavy.eta(8.0), [round(12 * 0.5 * 0.8, 1), round(12 * 0.5 * 1.35, 1)])

    def test_finished_is_zero_and_empty_is_none(self):
        t = PassEta(t0=0.0, total=2, total_weight=2.0)
        t.search_done(1.0, cached=False, weight=1.0)
        t.search_done(2.0, cached=False, weight=1.0)
        self.assertEqual(t.eta(2.0), [0.0, 0.0])
        self.assertIsNone(PassEta(t0=0.0, total=0, total_weight=0.0).eta(1.0))

    def test_work_left_never_rounds_to_zero(self):
        """With searches left it never rounds to [0, 0] (= all done, "finishing…"), even on a very fast budget."""
        t = PassEta(t0=0.0, total=40, total_weight=40.0)
        for k in range(39):
            t.search_done(0.001 * k, cached=False, weight=1.0)
        with mock.patch.object(eta_mod, "MIN_SPAN_S", 0.0):
            rng = t.eta(0.038)
        self.assertEqual(rng, [0.0, eta_mod.MIN_HI_S])
        t.search_done(0.039, cached=False, weight=1.0)
        self.assertEqual(t.eta(0.039), [0.0, 0.0])          # [0, 0] only once everything is done

    def test_weight_is_sqrt_pieces(self):
        self.assertEqual(position_weight(16), 4.0)
        self.assertEqual(position_weight(0), 1.0)
        self.assertAlmostEqual(position_weight(32) / position_weight(3), 3.27, places=2)

    def test_constant_rate(self):
        """0.78 s per search · 4 engines · 98 positions: at 25/50/75% the actual remaining time is inside the range."""
        for f in (0.25, 0.5, 0.75):
            with self.subTest(f=f):
                rng, actual, _naive = shown_at([0.78] * 98, [False] * 98, f)
                self.assertTrue(inside(rng, actual), (rng, actual))

    def test_startup_lag_is_left_out(self):
        """The 4 s engine start-up is left out of the rate (measured from the first finish)."""
        for f in (0.25, 0.5, 0.75):
            with self.subTest(f=f):
                rng, actual, _naive = shown_at([0.78] * 98, [False] * 98, f, startup=4.0)
                self.assertTrue(inside(rng, actual), (rng, actual))

    def test_jittered_rate_many_seeds(self):
        """With uneven search times (log-normal σ 0.3) the actual time is inside the range at 50% and 75%, for all 40 seeds."""
        for seed in range(40):
            durations = jittered([0.78] * 98, seed)
            for f in (0.5, 0.75):
                with self.subTest(seed=seed, f=f):
                    rng, actual, _naive = shown_at(durations, [False] * 98, f)
                    self.assertTrue(inside(rng, actual), (rng, actual))

    def test_endgame_gets_faster(self):
        """Searches get 3x faster as pieces come off (measured: 0.22·√pieces s). With weights the actual time is inside
        the range at 50% and 75%; counting searches only (weight 1), the lower bound at 50% is above it."""
        pieces = endgame_game()
        weights = [position_weight(p) for p in pieces]
        base = [0.22 * w for w in weights]
        for seed in range(40):
            durations = jittered(base, seed)
            for f in (0.5, 0.75):
                with self.subTest(seed=seed, f=f):
                    rng, actual, _naive = shown_at(durations, [False] * len(pieces), f, weights=weights, startup=1.5)
                    self.assertTrue(inside(rng, actual), (rng, actual))
        rng, actual, _naive = shown_at(base, [False] * len(pieces), 0.5, startup=1.5)
        self.assertGreater(rng[0], actual)

    def test_cached_prefix_then_fresh(self):
        """The first 40 positions come from a warm cache: they are left out of the rate, so the ETA does not shrink."""
        durations = jittered([0.78] * 100, 7)
        cached = [k < 40 for k in range(100)]
        # At 50% the fresh searches may span under 2 s, so "measuring" (None) is allowed; at 75% there is a range.
        rng, actual, _naive = shown_at(durations, cached, 0.5)
        self.assertTrue(rng is None or inside(rng, actual), (rng, actual))
        rng, actual, _naive = shown_at(durations, cached, 0.75)
        self.assertTrue(inside(rng, actual), (rng, actual))
        # Counting cache hits in the rate would put the ETA at 50% under half the actual.
        finish, plies = simulate(durations, cached)
        now = plies[len(plies) // 2 - 1]
        done_all = sum(1 for x in finish if x <= now)
        naive = (100 - done_all) * now / done_all
        self.assertLess(naive, (plies[-1] - now) * 0.6)

    def test_slow_tail_follows_the_recent_rate(self):
        """A second half 2.5x slower is followed by the recent rate: the actual time is inside the range at 75%."""
        rng, actual, _naive = shown_at([0.6] * 50 + [1.5] * 50, [False] * 100, 0.75)
        self.assertTrue(inside(rng, actual), (rng, actual))

    def test_naive_formula_is_far_too_high(self):
        """The naive formula (median of cumulative elapsed × moves left) is several times the actual at 50%."""
        _rng, actual, naive = shown_at([0.78] * 98, [False] * 98, 0.5)
        self.assertGreater(naive[0], actual * 3)

    def test_burst_needs_a_span(self):
        """Eight fresh searches finishing within 5 ms give no rate (else [0.1, 0.2] s, "finishing…")."""
        t = PassEta(t0=0.0, total=100, total_weight=100.0)
        for k in range(8):
            t.search_done(3.0 + k * 0.0007, cached=False, weight=1.0)
        self.assertIsNone(t.eta(3.006))
        t.search_done(5.1, cached=False, weight=1.0)     # more than 2 s since the first finish
        rng = t.eta(5.1)
        self.assertIsNotNone(rng)
        self.assertGreater(rng[1], 10)

    def test_four_engine_lockstep(self):
        """Equal search times make four engines finish together: from the first range on, the actual time is inside it."""
        n = 98
        durations = [0.78] * n
        finish, plies = simulate(durations, [False] * n, startup=1.5)
        shown = 0
        for done in range(1, len(plies)):
            now = plies[done - 1]
            rng = tracker_at(finish, now).eta(now)
            if rng is None or rng == [0.0, 0.0]:
                continue
            shown += 1
            with self.subTest(done=done):
                self.assertTrue(inside(rng, plies[-1] - now), (rng, plies[-1] - now))
        self.assertGreater(shown, 30)

    def test_early_upper_end_uses_the_rate_from_the_start(self):
        """Early on (12 fresh searches, 4 s start-up) the rate from the first finish alone puts the upper end below the
        actual; the rate measured from the start backs it up."""
        n = 160
        weights = [position_weight(p) for p in endgame_game(n)]
        durations = jittered([0.22 * w for w in weights], 3)
        finish, plies = simulate(durations, [False] * n, startup=4.0)
        order = sorted(range(n), key=lambda k: finish[k])
        now = finish[order[11]]
        tracker = PassEta(t0=0.0, total=n, total_weight=sum(weights))
        for k in order[:12]:
            tracker.search_done(finish[k], False, weights[k])
        rng = tracker.eta(now)
        self.assertIsNotNone(rng)
        self.assertTrue(inside(rng, plies[-1] - now), (rng, plies[-1] - now))

    def test_constants(self):
        self.assertEqual((eta_mod.ETA_LOW, eta_mod.ETA_HIGH, eta_mod.MIN_FRESH, eta_mod.MIN_SPAN_S, eta_mod.RECENT),
                         (0.8, 1.35, 8, 2.0, 16))
        self.assertEqual((eta_mod.WAIT_LO, eta_mod.WAIT_HI, eta_mod.HEARTBEAT_S), (0.25, 2.0, 2.0))


def stalled_tail(n: int = 100, stall: float = 15.0, at: int | None = None, seed: int = 5):
    """A pass where one search (default: the last) takes `stall` s longer. (search finish times, ply finish times)."""
    durations = jittered([0.78] * n, seed)
    durations[n - 1 if at is None else at] += stall
    return simulate(durations, [False] * n, startup=1.5)


def tracker_at(finish: list[float], now: float) -> PassEta:
    tracker = PassEta(t0=0.0, total=len(finish), total_weight=float(len(finish)))
    for k in sorted(range(len(finish)), key=lambda k: finish[k]):
        if finish[k] <= now:
            tracker.search_done(finish[k], False, 1.0)
    return tracker


class WaitRuleTest(unittest.TestCase):
    """While time passes with no finish (the heartbeat re-measures), the range grows instead of shrinking."""

    def test_interval_never_shrinks_while_waiting(self):
        finish, _plies = stalled_tail()
        last = sorted(finish)[-2]                      # the moment only the stalled search is left
        tracker = tracker_at(finish, last)
        prev = tracker.eta(last)
        self.assertLess(prev[1], 1.0)                  # by rate alone: "under 1 s"
        for step in range(1, 61):
            now = last + 0.25 * step
            rng = tracker.eta(now)
            with self.subTest(wait=now - last):
                self.assertLessEqual(prev[0], rng[0])
                self.assertLessEqual(prev[1], rng[1])
                self.assertLessEqual(rng[0], rng[1])
                self.assertGreaterEqual(rng[0], round(eta_mod.WAIT_LO * (now - last), 1) - 0.05)
                self.assertGreaterEqual(rng[1], round(eta_mod.WAIT_HI * (now - last), 1) - 0.05)
            prev = rng

    def test_stays_in_range_during_a_long_last_search(self):
        """The last search takes 15 s longer: between S/(1+WAIT_HI) and S/(1+WAIT_LO) of waiting the actual remaining
        time is inside the range, and the upper end does not stay under 1 s."""
        finish, plies = stalled_tail()
        last = sorted(finish)[-2]
        end = plies[-1]
        stall = end - last
        tracker = tracker_at(finish, last)
        inside_n = 0
        for step in range(1, int(stall / 0.5)):
            now = last + 0.5 * step
            wait = now - last
            rng = tracker.eta(now)
            with mock.patch.object(eta_mod, "WAIT_HI", 0.0), mock.patch.object(eta_mod, "WAIT_LO", 0.0):
                rate_hi = tracker.eta(now)[1]                # the upper end from the rates alone
            with self.subTest(wait=wait):
                self.assertLessEqual(rng[0], rng[1])
                # The wait rule, up to rounding to 0.1 s: the range grows with the wait, and the upper end is no more
                # than the larger of the rate-only end and WAIT_HI × wait.
                self.assertGreaterEqual(rng[0], eta_mod.WAIT_LO * wait - 0.05)
                self.assertGreaterEqual(rng[1], eta_mod.WAIT_HI * wait - 0.05)
                self.assertLessEqual(rng[1], max(rate_hi, eta_mod.WAIT_HI * wait) + 0.1)
                if wait >= eta_mod.HEARTBEAT_S:
                    self.assertGreaterEqual(rng[1], 1.0)
                if stall / (1 + eta_mod.WAIT_HI) + 0.3 <= wait <= stall / (1 + eta_mod.WAIT_LO) - 0.3:
                    self.assertTrue(inside(rng, end - now, slack=0.1), (rng, end - now))
                    inside_n += 1
        self.assertGreater(inside_n, 10)
        # Without the wait rule the upper end is under 1 s.
        with mock.patch.object(eta_mod, "WAIT_HI", 0.0), mock.patch.object(eta_mod, "WAIT_LO", 0.0):
            self.assertLess(tracker.eta(last + stall / 2)[1], 1.0)

    def test_normal_flow_is_unchanged(self):
        """At a finish (waited 0 s) the range is the rate-only one."""
        finish, plies = simulate(jittered([0.78] * 98, 11), [False] * 98, startup=1.5)
        for done in (25, 50, 75):
            now = plies[done - 1]
            tracker = tracker_at(finish, now)
            with mock.patch.object(eta_mod, "WAIT_HI", 0.0), mock.patch.object(eta_mod, "WAIT_LO", 0.0):
                old = tracker.eta(now)
            self.assertEqual(tracker.eta(now), old)

    def test_mid_pass_stall_is_followed(self):
        """A middle search taking 20 s longer: the range follows the wait only once that search is the last one left."""
        finish, plies = stalled_tail(stall=20.0, at=60)
        order = sorted(finish)
        last = order[-2]
        tracker = tracker_at(finish, last)
        self.assertGreater(plies[-1] - last, 8.0)      # still a long way to go after all other searches finish
        wait = (plies[-1] - last) / 2
        rng = tracker.eta(last + wait)
        self.assertGreaterEqual(rng[1], eta_mod.WAIT_HI * wait - 0.05)
        self.assertTrue(inside(rng, plies[-1] - (last + wait), slack=0.1), (rng, plies[-1] - (last + wait)))


async def _cached_flag_analysis(_pool, board, *_args, **_kwargs):
    """The first two plies are cache hits, the rest are short fresh searches."""
    if board.ply() < 2:
        return SimpleNamespace(cached=True)
    await asyncio.sleep(0.01)
    return SimpleNamespace(cached=False)


class RunnerEtaTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        fresh_settings()
        self.game_id = import_pgn(SCHOLAR).id
        self.runner = JobRunner(FakeEngines())

    async def asyncTearDown(self) -> None:
        await self.runner.shutdown()

    async def test_progress_events_carry_eta_and_cumulative_seconds(self):
        # Fake results cannot be judged; a failed judgement stays unjudged and progress carries on.
        with mock.patch.object(cache, "analyse_cached", _cached_flag_analysis),                 self.assertLogs("chess_tutor.jobs.runner", level="WARNING"):
            handle = await self.runner.start_game_pass(self.game_id)
            await handle.task
        progress = [e.data for e in ring_events(handle.ring) if e.name == "progress"]
        self.assertEqual(len(progress), handle.total)
        for p in progress:
            self.assertIn("eta_s", p)
            self.assertTrue(p["eta_s"] is None or (len(p["eta_s"]) == 2 and p["eta_s"][0] <= p["eta_s"][1]))
        seconds = [p["seconds"] for p in progress]
        self.assertEqual(seconds, sorted(seconds))            # cumulative elapsed, so it never decreases
        self.assertTrue(any(p["eta_s"] is not None for p in progress))
        tracker = handle._eta
        self.assertEqual(tracker.finished, tracker.total)
        self.assertEqual(len(tracker.fresh_times), tracker.total - 2)   # the two cache hits are left out of the rate
        self.assertIsNone(handle.eta_s())                     # a finished job has no ETA

    async def test_heartbeat_while_the_last_search_stalls(self):
        """The last search stalls 1.2 s (heartbeat 0.1 s): events keep coming and the range is never [0, 0] nor shrinks.
        The heartbeat does not write to the DB and is not sent after `done`."""
        last_ply = handle_plies(self.game_id) - 1     # the mate position is not searched; the one before is last

        async def stall_last(_pool, board, *_args, **_kwargs):
            await asyncio.sleep(1.2 if board.ply() == last_ply else 0.01 * (board.ply() + 1))
            return SimpleNamespace(cached=False)

        with mock.patch.object(cache, "analyse_cached", stall_last), \
                mock.patch.object(eta_mod, "HEARTBEAT_S", 0.1), mock.patch.object(eta_mod, "MIN_FRESH", 2), \
                mock.patch.object(eta_mod, "MIN_SPAN_S", 0.0), \
                mock.patch("chess_tutor.jobs.runner._write_progress", wraps=runner_mod._write_progress) as writes, \
                self.assertLogs("chess_tutor.jobs.runner", level="WARNING"):
            handle = await self.runner.start_game_pass(self.game_id)
            await handle.task
        events = ring_events(handle.ring)
        progress = [e.data for e in events if e.name == "progress"]
        beats = [p for p in progress if p.get("heartbeat")]
        real = [p for p in progress if not p.get("heartbeat")]
        self.assertEqual(len(real), handle.total)
        self.assertEqual(writes.call_count, handle.total)      # the heartbeat does not write to the DB
        self.assertGreaterEqual(len(beats), 5)                  # 1.2 s / 0.1 s — events keep coming
        self.assertEqual(events[-1].name, "done")              # nothing after done
        for p in beats:
            self.assertLess(p["done"], p["total"])
            self.assertIsNone(p["ply"])
            self.assertNotEqual(p["eta_s"], [0.0, 0.0])
            self.assertGreater(p["eta_s"][1], 0.0)
        his = [p["eta_s"][1] for p in beats]
        self.assertEqual(his, sorted(his))                     # the upper end grows with the wait
        self.assertGreaterEqual(his[-1], eta_mod.WAIT_HI * 0.8)
        seconds = [p["seconds"] for p in progress]
        self.assertEqual(seconds, sorted(seconds))
        labels = [(p["total"] - p["done"], p["eta_s"]) for p in beats]
        # The real TS `etaLabel` never says "finishing…" for a heartbeat range.
        try:
            out = await asyncio.to_thread(run_harness, [
                {"id": f"b{i}", "module": "lib/jobEta.ts", "fn": "etaLabel", "args": [rem, eta, 0]}
                for i, (rem, eta) in enumerate(labels)])
        except unittest.SkipTest:
            return
        for i, (rem, _eta) in enumerate(labels):
            self.assertGreater(rem, 0)
            self.assertNotEqual(out[f"b{i}"], "마무리 중…", labels[i])

    async def test_published_done_never_goes_back(self):
        """DB write threads finish in any order: even if the write for done=1 is late, the sent `done` and `seconds`
        never decrease. Every ply is sent once and the last `done` is the total."""
        real_write = runner_mod._write_progress

        def slow_first(job_id, done, row):
            if done == 1:
                time.sleep(0.3)            # inside the thread — the loop keeps sending other plies
            real_write(job_id, done, row)

        with mock.patch.object(cache, "analyse_cached", _cached_flag_analysis), \
                mock.patch("chess_tutor.jobs.runner._write_progress", slow_first), \
                self.assertLogs("chess_tutor.jobs.runner", level="WARNING"):
            handle = await self.runner.start_game_pass(self.game_id)
            await handle.task
        progress = [e.data for e in ring_events(handle.ring) if e.name == "progress" and not e.data.get("heartbeat")]
        dones = [p["done"] for p in progress]
        self.assertEqual(dones, sorted(dones), dones)
        self.assertEqual(dones[-1], handle.total)
        self.assertEqual(progress[-1]["ply"], 1)               # the late-written ply went out last (not with done=1)
        self.assertEqual(sorted(p["ply"] for p in progress), list(range(1, handle.total + 1)))
        seconds = [p["seconds"] for p in progress]
        self.assertEqual(seconds, sorted(seconds))

    async def test_heartbeat_stops_on_cancel(self):
        """Cancelling stops the heartbeat too: no progress events after the cancel."""
        async def forever(_pool, board, *_args, **_kwargs):
            await asyncio.sleep(0.01 if board.ply() < 3 else 60)
            return SimpleNamespace(cached=False)

        with mock.patch.object(cache, "analyse_cached", forever), \
                mock.patch.object(eta_mod, "HEARTBEAT_S", 0.05), mock.patch.object(eta_mod, "MIN_FRESH", 2), \
                mock.patch.object(eta_mod, "MIN_SPAN_S", 0.0), \
                self.assertLogs("chess_tutor.jobs.runner", level="WARNING"):
            handle = await self.runner.start_game_pass(self.game_id)
            await asyncio.sleep(0.4)
            await self.runner.cancel(handle.id)
            n = len(ring_events(handle.ring))
            await asyncio.sleep(0.3)
        # Only the first three searches finish; heartbeats went out while the rest waited.
        events = ring_events(handle.ring)
        self.assertEqual(handle.state, "cancelled")
        self.assertEqual(len(events), n)
        self.assertEqual(events[-1].name, "done")
        self.assertTrue(any(e.name == "progress" and e.data.get("heartbeat") for e in events))


if __name__ == "__main__":
    unittest.main()
