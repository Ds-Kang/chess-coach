"""Frontend i18n: the typed skeleton and the translated screens.

No app module outside `i18n/` and `dev/` has a Hangul string literal, except the listed ones (TypeScript parser in
`ts_hangul.mjs`; skipped without node/TypeScript); the English pack and neutral modules have none at all. Every pack is
registered in `vite.config.ts` `LOCALES`; English ends in `satisfies Messages`, the others in `satisfies Translation`
(any part, the rest English). Grammar helpers and number formats are checked through `ts_harness.mjs`, with the Korean
pack and with the default (English) one.
"""
from __future__ import annotations

import json
import re
import unittest
from pathlib import Path

from tests.ts_bridge import CHESS_JS, run_harness, run_node

REPO = Path(__file__).resolve().parents[2]
SRC = REPO / "frontend" / "src"
SCANNER = Path(__file__).with_name("ts_hangul.mjs")
# Korean comments of every kind, no Korean literal: proves the scanner skips comments without relying on app code.
COMMENT_FIXTURE = Path(__file__).with_name("fixtures") / "hangul_comments.tsx"

# The only app modules allowed a Hangul literal, with the reason. Everything else reads its text from the packs.
HANGUL_ALLOWED = {
    "lib/opponentRoles.ts": "its regexes parse the Korean coach's answers (who plays a move); nothing is shown",
}
# Left out of the scan: the packs, the Korean-only dev screens and the test helpers; `*.test.ts(x)` files are too.
NOT_SCANNED = ("i18n", "dev", "test")


def _app_modules() -> list[str]:
    out = []
    for path in SRC.rglob("*.ts*"):
        rel = path.relative_to(SRC).as_posix()
        if rel.split("/", 1)[0] in NOT_SCANNED or re.search(r"\.test\.tsx?$", rel):
            continue
        out.append(rel)
    return sorted(out)


# A static (`from '…'`) or dynamic (`import('…')`) import of a pack folder: `i18n/ko`, `i18n/en/style`, `@/i18n/ko/index`.
_PACK_NAMES = "|".join(sorted(p.name for p in (SRC / "i18n").iterdir() if p.is_dir()))
PACK_IMPORT = re.compile(
    r"""(?:\bfrom\s*|\bimport\s*\(\s*)['"`](?:[./]*|@/)i18n/(?P<pack>""" + _PACK_NAMES + r""")(?=['"`/])""")

# Language-neutral i18n modules: no Hangul at all, comments included.
NEUTRAL = ["i18n/index.ts", "i18n/pack.ts", "i18n/schema.ts", "i18n/fallback.ts"]


def _scan(files: list[str]) -> dict:
    return run_node(SCANNER, *files)


def _packs() -> list[Path]:
    return sorted(p for p in (SRC / "i18n").iterdir() if p.is_dir() and (p / "index.ts").exists())


class NoHangulLiteralTest(unittest.TestCase):
    def test_no_hangul_literal_outside_the_packs(self):
        modules = _app_modules()
        # The review page and its panels are in the scan (a broken walk would pass with nothing scanned).
        for rel in ("pages/ReviewPage.tsx", "panels/FactPanel.tsx", "panels/chat/ChatWait.tsx", *HANGUL_ALLOWED):
            self.assertIn(rel, modules)
        out = _scan(modules)
        for rel in modules:
            with self.subTest(file=rel):
                if rel in HANGUL_ALLOWED:
                    # An exception that no longer has Korean is dropped from the list.
                    self.assertTrue(out[rel], f"{rel} has no Hangul literal any more: remove it from HANGUL_ALLOWED")
                else:
                    self.assertEqual(out[rel], [])

    def test_scanner_sees_strings_jsx_and_regexes_but_not_comments(self):
        # The Korean pack is the one place Korean literals live: the scanner must find them there.
        fixture = str(COMMENT_FIXTURE)
        out = _scan(["i18n/ko/common.ts", "i18n/ko/style.ts", fixture])
        kinds = {hit["kind"] for hit in out["i18n/ko/style.ts"]}
        self.assertTrue({"StringLiteral", "TemplateHead", "RegularExpressionLiteral"} <= kinds, kinds)
        self.assertTrue(out["i18n/ko/common.ts"])
        # The fixture has Korean `//`, `/* */` and JSX `{/* */}` comments and no Korean literal: none of them count.
        text = COMMENT_FIXTURE.read_text(encoding="utf-8")
        for pattern in (r"//[^\n]*[가-힣]", r"(?<!\{)/\*[^*]*[가-힣]", r"\{/\*[^*]*[가-힣]"):
            self.assertRegex(text, pattern)
        self.assertEqual(out[fixture], [])

    def test_english_pack_and_neutral_modules_have_no_hangul(self):
        files = sorted(p.relative_to(SRC).as_posix() for p in (SRC / "i18n" / "en").glob("*.ts")) + NEUTRAL
        self.assertGreaterEqual(len(files), 8)
        for rel in files:
            with self.subTest(file=rel):
                self.assertNotRegex((SRC / rel).read_text(encoding="utf-8"), r"[㄰-㆏가-힣]")


class PackRegistryTest(unittest.TestCase):
    def test_every_pack_is_registered_and_typed(self):
        config = (REPO / "frontend" / "vite.config.ts").read_text(encoding="utf-8")
        registered = re.search(r"const LOCALES = \{([^}]*)\}", config)
        self.assertIsNotNone(registered)
        names = [p.name for p in _packs()]
        self.assertEqual(names, ["en", "ko"])
        for name in names:
            with self.subTest(pack=name):
                self.assertIn(f"{name}: ", registered.group(1))
                self.assertIn(f"import {{ META as {name.upper()}_META }} from './src/i18n/{name}/meta.ts'", config)
                index = (SRC / "i18n" / name / "index.ts").read_text(encoding="utf-8")
                # English is complete; another pack is any part of it, the rest English (`i18n/fallback.ts`).
                self.assertIn("} satisfies Messages" if name == "en" else "} satisfies Translation", index)
                meta = (SRC / "i18n" / name / "meta.ts").read_text(encoding="utf-8")
                self.assertNotIn("import ", meta.split("*/", 1)[-1])
        # tsc and the TS harness read pack.ts as written: the default pack.
        self.assertIn("export { default } from './en/index'", (SRC / "i18n" / "pack.ts").read_text(encoding="utf-8"))
        self.assertIn("const DEFAULT_LOCALE: LocaleTag = 'en'", config)

    def test_only_the_packs_import_a_pack(self):
        # Screens read the active pack through `i18n/index.ts`; a direct import of a pack would put it into every bundle.
        offenders = []
        for path in SRC.rglob("*.ts*"):
            rel = path.relative_to(SRC).as_posix()
            if rel.startswith("i18n/"):
                continue
            for match in PACK_IMPORT.finditer(path.read_text(encoding="utf-8")):
                offenders.append((rel, match.group("pack")))
        self.assertEqual(offenders, [])

    def test_pack_import_pattern(self):
        # Static and dynamic imports, with or without a path after the pack folder, any quote, relative or alias.
        hits = [
            "import ko from '../i18n/ko'",
            'import { x } from "../i18n/en/style"',
            "export { default } from '@/i18n/ko/index'",
            "const p = await import('../../i18n/en')",
            "lazy(() => import(`@/i18n/ko/index.ts`))",
            "import type { M } from 'i18n/ko'",
        ]
        misses = [
            "import { m } from '../i18n'",
            "import type { Messages } from '../i18n/schema'",
            "import { x } from '../i18n/kodak'",
            "import pack from './pack'",
        ]
        for line in hits:
            with self.subTest(hit=line):
                self.assertIsNotNone(PACK_IMPORT.search(line))
        for line in misses:
            with self.subTest(miss=line):
                self.assertIsNone(PACK_IMPORT.search(line))


class FormatTsTest(unittest.TestCase):
    """The screen helpers run once with the Korean pack (`--locale=ko`, as the Vite plugin swaps it in) and once with
    `pack.ts` as written (the default, English). `board/viz.ts` needs chess.js, so it runs only with
    `frontend/node_modules`."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.calls: list[dict] = []
        cls.default_calls: list[dict] = []
        cls.expect: dict[str, object] = {}

        def call(module: str, fn: str, args: list, want: object, *, default: bool = False) -> None:
            cid = f"{module}:{fn}:{json.dumps(args, ensure_ascii=False)}"
            (cls.default_calls if default else cls.calls).append({"id": cid, "module": module, "fn": fn, "args": args})
            cls.expect[cid] = want

        # Korean pack outputs (lib/format.ts, lib/styleCopy.ts).
        for word, want in [("나이트", "나이트로"), ("퀸", "퀸으로"), ("d5", "d5로"), ("d6", "d6으로"), ("e1", "e1로"),
                           ("f3", "f3으로"), ("Nm", "Nm으로"), ("1660", "1660으로")]:
            call("i18n/ko/grammar.ts", "withRo", [word], want)
        for word, want in [("시간패", "는"), ("기물 걸어 두기", "는"), ("놓친 공짜 기물", "은"), ("40%", "는")]:
            call("i18n/ko/grammar.ts", "topicParticle", [word], want)
        for word, want in [("40%", "가"), ("1% 미만", "이"), ("3판", "이"), ("+4%p", "가"), ("12", "가"), ("10", "이")]:
            call("i18n/ko/grammar.ts", "subjectParticle", [word], want)
        for value, want in [(0.4027, "40%"), (0.004, "1% 미만"), (0, "0%")]:
            call("lib/styleCopy.ts", "fmtShare", [value], want)
        call("lib/styleCopy.ts", "fmtPer100", [3.307], "100수당 3.3번")
        call("lib/styleCopy.ts", "fmtDuration", [30], "1분 안에")
        call("lib/styleCopy.ts", "fmtDuration", [250], "약 4분")
        for n, want in [(800_000, "80만"), (1_430_000, "143만"), (9_999, "9,999"), (250_000_000, "2.5억")]:
            call("lib/format.ts", "formatNodes", [n], want)
        call("lib/format.ts", "formatCount", [2875], "2,875")
        call("lib/format.ts", "formatTimeClass", ["blitz"], "블리츠")
        call("lib/format.ts", "terminationFor", ["win", "resign", True], "상대 기권")
        call("lib/format.ts", "formatWhiteResult", ["loss"], "흑 승")
        call("lib/format.ts", "httpFallback", [503], "서버에 연결하지 못했어요. 앱이 켜져 있는지 확인해 주세요.")
        # Review-screen formats through the Korean pack.
        call("lib/format.ts", "formatSpent", [95], "1분 35초")
        call("lib/format.ts", "formatEta", [[180, 420]], "약 3~7분")
        call("lib/format.ts", "formatDrop", [1.5], "1.5점 하락")
        call("lib/format.ts", "materialTrade", [{"p": 2}, {"n": 1}, True], "내가 폰 2개를 더 가졌고 상대가 나이트 1개를 더 가졌어요")
        call("lib/mistakes.ts", "theirsMove", [2, 0, "white", False], "흑의 수")
        if CHESS_JS.exists():
            arrow = {"emphasis": "solid", "label": "최선", "from": "e2", "to": "e4", "san": "e4"}
            viz = {"arrows": [arrow], "polylines": [], "squares": [], "badge": None, "dropped": {"arrows": 2}}
            call("board/viz.ts", "vizSummary", [viz], "화살표 최선: e2에서 e4로 (e4). 화살표 2개 생략.")
        # The English pack's formats.
        for n, want in [(12_345, "12K"), (800_000, "800K"), (999_499, "999K"), (999_500, "1M"), (1_230_000, "1.2M"),
                        (1_430_000, "1.4M"), (2_500_000_000, "2.5B")]:
            call("i18n/en/common.ts", "compact", [n], want)
        call("i18n/en/grammar.ts", "count", [2875], "2,875")
        call("i18n/en/grammar.ts", "counted", [1, "game"], "1 game")
        call("i18n/en/grammar.ts", "counted", [3, "loss", "losses"], "3 losses")
        call("i18n/en/grammar.ts", "join", [["Bullet", "Blitz", "Rapid"]], "Bullet, Blitz and Rapid")
        call("i18n/en/grammar.ts", "share", [0.004], "under 1%")
        call("i18n/en/grammar.ts", "ptsRange", [[-0.11, 0.04]], "−11 to +4 percentage points")
        call("i18n/en/grammar.ts", "pts", [0.01], "+1 percentage point")
        call("i18n/en/grammar.ts", "range", ["35%", "45%"], "35–45%")
        call("i18n/en/grammar.ts", "range", ["Aug 2023", "Oct 2026"], "Aug 2023 – Oct 2026")
        call("i18n/ko/grammar.ts", "range", ["35%", "45%"], "35% ~ 45%")
        call("i18n/ko/grammar.ts", "ptsRange", [[-0.11, 0.04]], "−11~+4%p")
        # Months: the harness passes JSON, so the month helpers are reached through the copy module (epoch seconds,
        # mid-month so every time zone gives the same month).
        call("lib/styleCopy.ts", "fmtMonth", [1692100000], "2023-08")
        call("lib/styleCopy.ts", "fmtMonthShort", [1692100000], "23.08")
        # The same screen helpers with the default pack: English.
        call("lib/styleCopy.ts", "fmtShare", [0.004], "under 1%", default=True)
        call("lib/styleCopy.ts", "fmtMonth", [1692100000], "Aug 2023", default=True)
        call("lib/format.ts", "formatTimeClass", ["blitz"], "Blitz", default=True)
        call("lib/format.ts", "formatWhiteResult", ["loss"], "Black won", default=True)
        call("lib/format.ts", "formatDrop", [1.5], "1.5-point drop", default=True)
        call("lib/mistakes.ts", "theirsMove", [2, 0, "white", False], "Black's move", default=True)
        cls.out = run_harness(cls.calls, locale="ko") | run_harness(cls.default_calls, locale=None)

    def test_outputs(self):
        for cid, want in self.expect.items():
            with self.subTest(cid=cid):
                got = self.out[cid]
                if isinstance(got, dict) and "error" in got:
                    self.fail(got["error"])
                self.assertEqual(got, want)

    def test_viz_summary_runs_with_chess_js(self):
        if not CHESS_JS.exists():
            self.skipTest("frontend/node_modules/chess.js is missing (no npm install): board/viz.ts is not run")
        self.assertTrue(any(cid.startswith("board/viz.ts:") for cid in self.expect))


if __name__ == "__main__":
    unittest.main()
