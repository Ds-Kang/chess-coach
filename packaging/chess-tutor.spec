# -*- mode: python ; coding: utf-8 -*-
"""Chess Coach — onedir exe.

Why onedir: onefile unpacks into a temporary folder on every start, so it starts slowly,
and it triggers antivirus false positives more often. Also, we keep frontend/dist and tools/stockfish next to the exe
in the same layout as the repo (see config._repo_root), so onedir fits as is.

Assets are not added as datas here. PyInstaller 6 puts datas under `_internal/`,
while our path resolution is relative to the exe folder. build_exe.py copies them after the build. The only datas are
the licence texts of the bundled packages (`packaging/licences.py`), which nothing reads at runtime.
"""
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_submodules

REPO = Path(SPECPATH).resolve().parent
BACKEND = REPO / "backend"
# collect_submodules imports the package in a subprocess that gets this sys.path; `pathex` below comes too late for it,
# and without the package on the path it silently returns nothing.
sys.path.insert(0, str(BACKEND))

from chess_tutor import __version__  # noqa: E402

hidden = []
# Providers and routers are imported lazily inside functions (llm/factory.py), so including the whole package is safe.
# The corpus invariant checker is a dev tool (it uses TestClient) and stays out of the app.
hidden += collect_submodules("chess_tutor", filter=lambda name: not name.startswith("chess_tutor.dev.invariants"))
# Locale packs are imported by name only (locales.get_pack), so static analysis never finds them.
_packs = [f"chess_tutor.locales.{p.name}" for p in sorted((BACKEND / "chess_tutor" / "locales").iterdir())
          if (p / "__init__.py").is_file()]
_missing = [name for name in _packs if name not in hidden]
if _missing:
    raise SystemExit(f"collect_submodules missed the locale packs {_missing}; "
                     "the exe would have no server-rendered text.")
# uvicorn picks implementations by string, which static analysis cannot follow.
hidden += [
    "uvicorn.logging",
    "uvicorn.loops", "uvicorn.loops.auto", "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http", "uvicorn.protocols.http.auto", "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets", "uvicorn.protocols.websockets.auto",
    "uvicorn.lifespan", "uvicorn.lifespan.on", "uvicorn.lifespan.off",
]
# pywebview is optional (the exe falls back to the browser), but bundle it when it is installed.
try:
    hidden += collect_submodules("webview")
except Exception:
    pass

a = Analysis(
    [str(REPO / "packaging" / "entry.py")],
    pathex=[str(BACKEND)],
    binaries=[],
    datas=[],
    hiddenimports=hidden,
    hookspath=[],
    runtime_hooks=[],
    # Heavy packages we do not use. Including them only adds size.
    excludes=["tkinter", "matplotlib", "numpy", "PIL", "pytest", "IPython", "PyInstaller",
              "chess_tutor.dev.invariants", "fastapi.testclient", "starlette.testclient"],
    noarchive=False,
)

sys.path.insert(0, str(REPO / "packaging"))
from licences import licence_datas, top_level_names  # noqa: E402

_licences, _unlicensed = licence_datas(top_level_names(a.pure) | top_level_names(a.binaries))
if _unlicensed:
    print(f"warning: no licence file in the metadata of {', '.join(_unlicensed)}; check THIRD_PARTY_NOTICES.txt")
a.datas += _licences

pyz = PYZ(a.pure)


def version_resource(version: str):
    """The Windows version resource (file Properties › Details), from the app's one version."""
    from PyInstaller.utils.win32.versioninfo import (FixedFileInfo, StringFileInfo, StringStruct, StringTable,
                                                      VarFileInfo, VarStruct, VSVersionInfo)

    numbers = tuple(int(part) for part in version.split(".")) + (0,)
    strings = [
        StringStruct("ProductName", "Chess Coach"),
        StringStruct("FileDescription", "Chess Coach"),
        StringStruct("ProductVersion", version),
        StringStruct("FileVersion", version),
        StringStruct("OriginalFilename", "chess-tutor.exe"),
        StringStruct("LegalCopyright", "GPL-3.0-or-later"),
    ]
    return VSVersionInfo(
        ffi=FixedFileInfo(filevers=numbers, prodvers=numbers),
        kids=[StringFileInfo([StringTable("040904B0", strings)]), VarFileInfo([VarStruct("Translation", [1033, 1200])])],
    )


exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="chess-tutor",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,          # UPX increases antivirus false positives, especially for unsigned releases.
    console=True,       # logs must be visible for now. Window mode comes with pywebview.
    disable_windowed_traceback=False,
    icon=str(REPO / "packaging" / "chess-tutor.ico"),   # rendered from frontend/public/favicon.svg by packaging/make_icon.py
    version=version_resource(__version__),
)

coll = COLLECT(
    exe,
    a.binaries,
    a.datas,
    strip=False,
    upx=False,
    name="chess-tutor",
)
