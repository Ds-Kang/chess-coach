"""Load the repo root's .env into environment variables. Variables already set win."""
import os
import sys
from pathlib import Path


def _repo_root() -> Path:
    """The repo root when run from source, the exe's folder in a PyInstaller bundle.

    In a bundle `__file__` points inside `_MEIPASS`, so `parents[2]` would be wrong. With the exe folder as root,
    `frontend/dist`, `tools/`, `data/` and `.env` keep the repo's relative layout.
    """
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


REPO_ROOT = _repo_root()


def load_env(path: Path = REPO_ROOT / ".env") -> None:
    if not path.exists():
        return
    # utf-8-sig: Windows PowerShell 5.1's `Out-File -Encoding utf8` adds a BOM, which as plain utf-8 would stick to the
    # first key name (`\ufeffKEY`) and silently drop the first setting.
    for line in path.read_text(encoding="utf-8-sig").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


def env(key: str, default: str | None = None) -> str | None:
    value = os.environ.get(key)
    return value if value not in (None, "") else default


def private_root() -> Path:
    """The private data folder: `CHESS_TUTOR_PRIVATE_DIR` if set (relative to the repo root if relative), else the
    repo root's `private/` (gitignored).

    Raw bench results (`bench/`) and test candidates (`eval/`) holding FENs and game URLs of real games live here,
    never in the public tree (`docs/`). The folder may be missing; readers handle that.
    """
    load_env()
    path = Path(env("CHESS_TUTOR_PRIVATE_DIR") or "private").expanduser()
    return path if path.is_absolute() else REPO_ROOT / path
