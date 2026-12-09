"""Static scans of the `chess_tutor` source for the boundary tests (imports, Hangul literals)."""
from __future__ import annotations

import ast
import re
from pathlib import Path

PACKAGE = Path(__file__).resolve().parents[1] / "chess_tutor"
HANGUL = re.compile(r"[가-힣ㄱ-ㆎ]")
LOG_METHODS = {"debug", "info", "warning", "error", "exception", "critical", "log"}


def imports_of(path: Path) -> list[tuple[str, list[str]]]:
    """A file's imports → (absolute module name, imported names). Relative imports resolve against the package."""
    package = ".".join(path.relative_to(PACKAGE.parent).parent.parts)
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [(alias.name, []) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = package.split(".")
            if node.level:
                base = base[:len(base) - (node.level - 1)]
                name = ".".join(base + ([node.module] if node.module else []))
            else:
                name = node.module or ""
            out.append((name, [alias.name for alias in node.names]))
    return out


def hangul_literals(path: Path) -> list[tuple[int, str, str]]:
    """Hangul strings except docstrings and log arguments (f-string parts included) → `(line, place, string)`.

    The place is the enclosing function/class name (`Class.func`, defaults and decorators included); at module level
    it is the assigned name (`<module>` if none).
    """
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):      # docstrings and attribute notes
            skip.add(id(node.value))
        if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                and node.func.attr in LOG_METHODS and isinstance(node.func.value, ast.Name)
                and node.func.value.id in ("log", "logger", "logging")):
            for sub in ast.walk(node):
                skip.add(id(sub))
    out: list[tuple[int, str, str]] = []

    def visit(node: ast.AST, scope: list[str]) -> None:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            scope = [*scope, node.name]
        elif not scope and isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            names = [t.id for t in targets if isinstance(t, ast.Name)]
            scope = names[:1] or scope
        if (isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
                and HANGUL.search(node.value)):
            out.append((node.lineno, ".".join(scope) or "<module>", node.value))
        for child in ast.iter_child_nodes(node):
            visit(child, scope)

    visit(tree, [])
    return sorted(out)
