"""Wire fields never name a language: no string key in the backend and no property in the frontend ends in `_ko`
(`docs/WEBAPP_CONTRACT.md`, fact sheet v1.5). The Korean pack's own names and the static notes in `shared/*.json` are
not wire fields."""
from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

from tests.source_scan import PACKAGE

FRONTEND = PACKAGE.parents[1] / "frontend" / "src"
SCRIPTS = PACKAGE.parents[1] / "scripts"
KO_NAME = re.compile(r"^_?[a-z][a-z0-9_]*_ko$")
TS_FIELD = re.compile(r"(?<![A-Za-z0-9_$])([a-z][a-z0-9_]*_ko)\??\s*:|\.([a-z][a-z0-9_]*_ko)\b|\[['\"]([a-z][a-z0-9_]*_ko)['\"]\]")
TS_COMMENT = re.compile(r"//.*$|/\*.*?\*/|^\s*\*.*$")

ALLOWED = {
    **dict.fromkeys(("lib/palette.ts", "dev/OverlayGalleryTab.tsx", "dev/kit/DevBoard.tsx", "i18n/palettePacks.test.ts"),
                    "reads the explanatory `*_ko` notes of `shared/viz_palette.json`, a static file the API never sends"),
    **dict.fromkeys(("store/importStore.ts", "store/importStore.test.ts"),
                    "reads an import snapshot that an older build saved in sessionStorage"),
}


def _backend_keys(path: Path) -> list[tuple[int, str]]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    docstrings = {id(node.value) for node in ast.walk(tree)
                  if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)}
    return [(node.lineno, node.value) for node in ast.walk(tree)
            if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in docstrings
            and KO_NAME.match(node.value)]


class WireNamesTest(unittest.TestCase):
    def test_backend_string_keys(self):
        found = []
        for path in sorted([*PACKAGE.rglob("*.py"), *SCRIPTS.rglob("*.py")]):
            if path.is_relative_to(PACKAGE / "locales" / "ko"):
                continue                      # the Korean pack's own constant and function names
            found += [(path.relative_to(PACKAGE.parents[1]).as_posix(), line, text) for line, text in _backend_keys(path)]
        self.assertEqual(found, [])

    def test_frontend_fields(self):
        found = []
        for path in sorted([*FRONTEND.rglob("*.ts"), *FRONTEND.rglob("*.tsx")]):
            rel = path.relative_to(FRONTEND).as_posix()
            if rel in ALLOWED:
                continue
            for number, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
                for match in TS_FIELD.finditer(TS_COMMENT.sub("", line)):
                    found.append((rel, number, next(g for g in match.groups() if g)))
        self.assertEqual(found, [])

    def test_the_scans_see_a_ko_field(self):
        self.assertTrue(KO_NAME.match("message_ko") and KO_NAME.match("_score_note_ko"))
        for sample in ("  message_ko: string", "body.phase_ko", "x['text_ko']", "{ note_ko?: string }"):
            self.assertTrue(TS_FIELD.search(sample), sample)
        self.assertIsNone(TS_FIELD.search("const LABEL_KO = 1; nameKo: string"))


if __name__ == "__main__":
    unittest.main()
