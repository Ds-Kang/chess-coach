"""Licence texts of the Python distributions the exe bundles, taken from their installed metadata (`*.dist-info`), so
the MIT, BSD and Apache terms that ask for the text to travel with the binary are met. `chess-tutor.spec` adds them as
datas, which land in `_internal/licenses/<distribution>/`; Python's own LICENSE.txt (which also covers the libraries
CPython bundles on Windows) goes to `_internal/licenses/Python/`."""
from __future__ import annotations

import re
import sys
from importlib import metadata
from pathlib import Path, PurePath

DEST = "licenses"
LICENCE_NAME = re.compile(r"^(LICEN[CS]E|COPYING|NOTICE|AUTHORS)", re.IGNORECASE)


def top_level_names(toc) -> set[str]:
    """Top-level import names in a PyInstaller TOC: module names of `a.pure`, destination paths of `a.binaries`."""
    names = set()
    for dest, _src, kind in toc:
        if kind == "PYMODULE":
            names.add(dest.split(".")[0])
        else:
            names.add(PurePath(dest.replace("\\", "/")).parts[0].split(".")[0])
    return names


def _licence_files(dist: metadata.Distribution) -> list[tuple[Path, PurePath]]:
    """(source, path under the dist-info folder) of every licence-like file inside the distribution's dist-info."""
    out = []
    for rel in dist.files or []:
        parts = PurePath(rel).parts
        info = next((i for i, p in enumerate(parts) if p.endswith((".dist-info", ".egg-info"))), None)
        if info is None:
            continue
        inner = PurePath(*parts[info + 1:])
        if inner.parts and (inner.parts[0] == "licenses" or LICENCE_NAME.match(inner.name)):
            src = Path(dist.locate_file(rel))
            if src.is_file():
                out.append((src, inner))
    return out


def licence_datas(top_names: set[str]) -> tuple[list[tuple[str, str, str]], list[str]]:
    """PyInstaller datas for the distributions that provide `top_names`, and the names of those without a licence
    file in their metadata (to check by hand)."""
    by_top = metadata.packages_distributions()
    dists = sorted({d for name in top_names for d in by_top.get(name, ())}, key=str.lower)
    datas: list[tuple[str, str, str]] = []
    missing: list[str] = []
    for name in dists:
        files = _licence_files(metadata.distribution(name))
        if not files:
            missing.append(name)
        for src, inner in files:
            datas.append((PurePath(DEST, name, inner).as_posix(), str(src), "DATA"))
    python_licence = Path(sys.base_prefix) / "LICENSE.txt"
    if python_licence.is_file():
        datas.append((f"{DEST}/Python/LICENSE.txt", str(python_licence), "DATA"))
    return datas, missing
