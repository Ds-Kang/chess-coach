"""Screen side of the time left: `lib/format.ts` `formatEta` and `formatProgress` (percent flooring), and `lib/jobEta.ts`
slow-position notices and time-left texts. Runs the real TS through `ts_harness.mjs`; skipped without node.
"""
from __future__ import annotations

import unittest

from tests.ts_bridge import run_harness

ETA_CASES = [
    (None, "—"),
    ([8, 14], "8~14초"),
    ([9, 9], "약 9초"),
    ([9.4, 9.6], "9~10초"),
    ([5, 3], "약 5초"),                    # upper below lower: clamp to lower
    ([60, 90], "60~90초"),                 # seconds up to 90 s
    ([60, 91], "약 1~2분"),                # beyond that minutes: lower floored, upper ceiled
    ([30, 95], "2분 안에"),                # lower under a minute: "within N min" (not raised to 1 min)
    ([59.4, 149], "3분 안에"),             # 149 s is not "~2 min" (upper is ceiled)
    ([100, 149], "약 1~3분"),
    ([100, 230], "약 1~4분"),
    ([150, 170], "약 2~3분"),
    ([120, 120], "약 2분"),
    ([180, 420], "약 3~7분"),
    ([None, 1], "—"),                     # not a number (null instead of NaN, since it is JSON)
]

SLOW_CASES = [
    ("too few", [0, 1, 2, 3], 30, None),
    ("under the 8 s floor", [0, 1, 2, 3, 4], 12, None),
    ("over the floor", [0, 1, 2, 3, 4], 12.5, {"waitedS": 8.5, "typicalS": 1}),
    ("bursts do not make the typical gap 0", [0, 0, 0, 0, 4, 4, 4, 4, 8, 8, 8, 8], 16.5,
     {"waitedS": 8.5, "typicalS": 8 / 11}),
    ("slow pass: 3x typical not reached", [0, 10, 20, 30, 40, 50], 80, None),
    ("slow pass: over 3x typical", [0, 10, 20, 30, 40, 50], 81, {"waitedS": 31, "typicalS": 10}),
    ("window uses the last 12 gaps", [0] + [100 + k for k in range(13)], 120.5, {"waitedS": 8.5, "typicalS": 1}),
]


LABEL_CASES = [
    # (name, positions left, server range, seconds since received, text)
    ("nothing left", 0, [3, 5], 0, "마무리 중…"),
    ("not measured yet", 40, None, 0, "남은 시간 재는 중…"),
    ("server says every search is done", 2, [0, 0], 0, "마무리 중…"),
    ("normal", 40, [8, 14], 1, "남은 시간 8~14초"),
    ("minutes", 120, [180, 420], 1, "남은 시간 약 3~7분"),
    ("under a second is not 'finishing'", 2, [0.3, 0.6], 0, "남은 시간 1초 안에"),
    ("upper end passed with work left", 2, [0.3, 0.6], 1, "2개 남았어요 · 계산 중이에요"),
    ("upper end passed mid-pass", 30, [8, 14], 14.5, "30개 남았어요 · 계산 중이에요"),
    ("smallest range with work left", 2, [0, 0.1], 0, "남은 시간 1초 안에"),
    ("upper end not passed yet", 30, [8, 14], 14, "남은 시간 8~14초"),
    ("heartbeat interval after a 4 s wait", 2, [1, 8], 0, "남은 시간 1~8초"),
]


PROGRESS_CASES = [
    # (done, total, text): the percentage is floored, so 199/200 is not 100%
    (199, 200, "199 / 200 포지션 (99%)"),
    (200, 200, "200 / 200 포지션 (100%)"),
    (29, 100, "29 / 100 포지션 (29%)"),      # 29/100*100 = 28.999…: multiply before dividing
    (57, 100, "57 / 100 포지션 (57%)"),
    (1, 3, "1 / 3 포지션 (33%)"),
    (2, 3, "2 / 3 포지션 (66%)"),
    (0, 72, "0 / 72 포지션 (0%)"),
    (80, 72, "80 / 72 포지션 (100%)"),       # capped at 100% even when over
    (5, 0, "5 포지션"),
]

# Playstyle indexing progress (`progressPercent`, same flooring).
PERCENT_CASES = [(2874, 2875, 99), (2875, 2875, 100), (29, 100, 29), (0, 0, 0)]


class JobEtaTsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        calls = [{"id": f"eta:{i}", "module": "lib/format.ts", "fn": "formatEta", "args": [eta]}
                 for i, (eta, _want) in enumerate(ETA_CASES)]
        calls += [{"id": f"label:{name}", "module": "lib/jobEta.ts", "fn": "etaLabel", "args": [rem, eta, age]}
                  for name, rem, eta, age, _want in LABEL_CASES]
        calls += [{"id": f"slow:{name}", "module": "lib/jobEta.ts", "fn": "slowWaitOf", "args": [times, now]}
                  for name, times, now, _want in SLOW_CASES]
        calls += [{"id": f"progress:{done}/{total}", "module": "lib/format.ts", "fn": "formatProgress",
                   "args": [done, total, "포지션"]} for done, total, _want in PROGRESS_CASES]
        calls += [{"id": f"percent:{done}/{total}", "module": "lib/format.ts", "fn": "progressPercent",
                   "args": [done, total]} for done, total, _want in PERCENT_CASES]
        calls.append({"id": "gap:none", "module": "lib/jobEta.ts", "fn": "typicalGapS", "args": [[0, 1, 2, 3]]})
        calls.append({"id": "gap:even", "module": "lib/jobEta.ts", "fn": "typicalGapS", "args": [[0, 2, 4, 6, 8]]})
        cls.out = run_harness(calls)

    def test_format_eta(self):
        for i, (eta, want) in enumerate(ETA_CASES):
            with self.subTest(eta=eta):
                self.assertEqual(self.out[f"eta:{i}"], want)

    def test_progress_percent_floors(self):
        for done, total, want in PERCENT_CASES:
            with self.subTest(done=done, total=total):
                self.assertEqual(self.out[f"percent:{done}/{total}"], want)

    def test_format_progress_floors(self):
        for done, total, want in PROGRESS_CASES:
            with self.subTest(done=done, total=total):
                self.assertEqual(self.out[f"progress:{done}/{total}"], want)

    def test_slow_wait(self):
        for name, _times, _now, want in SLOW_CASES:
            with self.subTest(name=name):
                got = self.out[f"slow:{name}"]
                if want is None:
                    self.assertIsNone(got)
                else:
                    self.assertAlmostEqual(got["waitedS"], want["waitedS"], places=6)
                    self.assertAlmostEqual(got["typicalS"], want["typicalS"], places=6)

    def test_eta_label(self):
        """"Finishing…" only when no positions are left or the server range is [0, 0]. Once the received upper end has
        passed, the text gives the number of positions left."""
        for name, _rem, _eta, _age, want in LABEL_CASES:
            with self.subTest(name=name):
                self.assertEqual(self.out[f"label:{name}"], want)

    def test_typical_gap(self):
        self.assertIsNone(self.out["gap:none"])
        self.assertEqual(self.out["gap:even"], 2)


if __name__ == "__main__":
    unittest.main()
