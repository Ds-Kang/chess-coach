"""Comments and docstrings are English: tracked `.py` files under `backend/`, `scripts/`, `packaging/` have no Hangul in
`#` comments (`tokenize`) or bare string statements (`ast`). Korean data (string values, regexes, pack messages,
fixtures) is not checked; the Korean locale pack quotes Korean words in its notes, so its files are in `ALLOWED`.
"""
from __future__ import annotations

import ast
import io
import re
import subprocess
import tokenize
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = ("backend", "scripts", "packaging")
HANGUL = re.compile(r"[가-힣㄰-㆏]")
ALLOWED = {
    # Korean locale pack: notes on Korean grammar and wording need the Korean words they talk about.
    "backend/chess_tutor/locales/ko/core.py",
    "backend/chess_tutor/locales/ko/josa.py",
    "backend/chess_tutor/locales/ko/lexicon.py",
    "backend/chess_tutor/locales/ko/render.py",
}


def _tracked_python_files() -> list[str]:
    try:
        out = subprocess.run(["git", "ls-files", "-z", "--", *ROOTS], cwd=REPO, capture_output=True, check=True)
        names = [n for n in out.stdout.decode("utf-8").split("\0") if n.endswith(".py")]
    except (OSError, subprocess.CalledProcessError):
        names = [p.relative_to(REPO).as_posix() for root in ROOTS for p in (REPO / root).rglob("*.py")
                 if "__pycache__" not in p.parts]
    return sorted(n for n in names if (REPO / n).is_file())


def hangul_in_comments(source: str) -> list[tuple[int, str]]:
    return [(tok.start[0], tok.string) for tok in tokenize.generate_tokens(io.StringIO(source).readline)
            if tok.type == tokenize.COMMENT and HANGUL.search(tok.string)]


def hangul_in_docstrings(source: str) -> list[tuple[int, str]]:
    return [(node.lineno, node.value.value) for node in ast.walk(ast.parse(source))
            if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str) and HANGUL.search(node.value.value)]


class CommentLanguageTest(unittest.TestCase):
    def test_comments_and_docstrings_have_no_hangul(self):
        files = _tracked_python_files()
        self.assertGreater(len(files), 100)
        for rel in files:
            if rel in ALLOWED:
                continue
            source = (REPO / rel).read_text(encoding="utf-8")
            if not HANGUL.search(source):
                continue
            for line, text in hangul_in_comments(source) + hangul_in_docstrings(source):
                with self.subTest(file=rel, line=line):
                    self.fail(text.strip()[:80])

    def test_allowlist_names_existing_files(self):
        files = set(_tracked_python_files())
        self.assertLessEqual(ALLOWED, files)

    def test_checker_tells_comments_and_docstrings_from_data(self):
        source = ('"""모듈."""\n'
                  'X = "한국어 값"  # English\n'
                  '"""속성 설명."""\n'
                  'def f():\n'
                  '    # 주석\n'
                  '    return re.compile(r"[가-힣]")\n')
        self.assertEqual([line for line, _ in hangul_in_comments(source)], [5])
        self.assertEqual(sorted(line for line, _ in hangul_in_docstrings(source)), [1, 3])


if __name__ == "__main__":
    unittest.main()
