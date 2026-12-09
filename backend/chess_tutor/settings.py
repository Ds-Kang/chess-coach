"""App settings; they change only through environment variables (`.env` at the repo root is loaded, set variables win).
`CHESS_TUTOR_` + MODE (dev|prod; unset: prod iff `frontend/dist/index.html` exists), DEV (mounts `/api/dev/*`, only when
set explicitly), CHAT_POOL, BATCH_POOL, HASH_MB, DB, DATA_ROOT (LOCALE is read by `locales`). `data_root` (DB, games)
differs from the read-only `repo_root`: a frozen exe writes to the OS user data folder. `get_settings()` caches;
`reset_settings()` re-reads."""
from __future__ import annotations

import os
import sys
from dataclasses import dataclass
from pathlib import Path

from .config import REPO_ROOT, env, load_env

APP_DIR_NAME = "chess-tutor"

# chat 2 + batch 4 = 6 engines (`docs/WEBAPP_CONTRACT.md` section 0).
DEFAULT_CHAT_POOL = 2
DEFAULT_BATCH_POOL = 4
DEFAULT_HASH_MB = 256
DEFAULT_DB = "data/tutor.db"

_TRUE = ("1", "true", "yes", "on", "y")


def _bool(value: str | None, default: bool = False) -> bool:
    if value is None:
        return default
    return value.strip().lower() in _TRUE


def _int(value: str | None, default: int, *, minimum: int = 0) -> int:
    """A non-number silently falls back to the default: one bad setting must not stop the app from starting."""
    try:
        parsed = int(str(value).strip())
    except (TypeError, ValueError):
        return default
    return parsed if parsed >= minimum else default


def _path(value: str | None, default: str, *, root: Path) -> Path:
    raw = (value or default).strip()
    path = Path(raw).expanduser()
    return path if path.is_absolute() else (root / path)


def _os_user_data_dir() -> Path:
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Local") / APP_DIR_NAME
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_DIR_NAME
    xdg = os.environ.get("XDG_DATA_HOME")
    return (Path(xdg) if xdg else Path.home() / ".local" / "share") / APP_DIR_NAME


def data_root(repo_root: Path) -> Path:
    """Root of what we write, not the read-only `repo_root`: the repo from source, the OS user data folder when frozen."""
    override = (env("CHESS_TUTOR_DATA_ROOT") or "").strip()
    if override:
        return Path(override).expanduser()
    if getattr(sys, "frozen", False):
        return _os_user_data_dir()
    return repo_root


@dataclass(frozen=True)
class Settings:

    repo_root: Path
    data_root: Path
    mode: str                 # "dev" | "prod"
    dev: bool
    chat_pool: int
    batch_pool: int
    hash_mb: int
    db_path: Path
    frontend_dist: Path
    chesscom_games_dir: Path

    @property
    def is_dev(self) -> bool:
        return self.mode == "dev"

    @property
    def frontend_index(self) -> Path:
        return self.frontend_dist / "index.html"

    @property
    def has_frontend_build(self) -> bool:
        return self.frontend_index.exists()

    def to_dict(self) -> dict:
        """A shape `/api/dev/health` can carry as is."""
        return {
            "mode": self.mode,
            "dev": self.dev,
            "chat_pool": self.chat_pool,
            "batch_pool": self.batch_pool,
            "hash_mb": self.hash_mb,
            "db_path": str(self.db_path),
            "data_root": str(self.data_root),
            "frontend_dist": str(self.frontend_dist),
            "has_frontend_build": self.has_frontend_build,
        }


def build_settings(root: Path | None = None) -> Settings:
    """Read the environment and build a new snapshot, bypassing the cache."""
    load_env()
    repo_root = Path(root) if root is not None else REPO_ROOT
    frontend_dist = repo_root / "frontend" / "dist"

    mode = (env("CHESS_TUTOR_MODE") or "").strip().lower()
    if mode not in ("dev", "prod"):
        mode = "prod" if (frontend_dist / "index.html").exists() else "dev"

    writable_root = data_root(repo_root)
    data_dir = writable_root / "data"
    return Settings(
        repo_root=repo_root,
        data_root=writable_root,
        mode=mode,
        # The developer API is mounted only with CHESS_TUTOR_DEV=1; the mode alone does not.
        dev=_bool(env("CHESS_TUTOR_DEV"), default=False),
        chat_pool=_int(env("CHESS_TUTOR_CHAT_POOL"), DEFAULT_CHAT_POOL, minimum=1),
        batch_pool=_int(env("CHESS_TUTOR_BATCH_POOL"), DEFAULT_BATCH_POOL, minimum=1),
        hash_mb=_int(env("CHESS_TUTOR_HASH_MB"), DEFAULT_HASH_MB, minimum=1),
        db_path=_path(env("CHESS_TUTOR_DB"), DEFAULT_DB, root=writable_root),
        frontend_dist=frontend_dist,
        chesscom_games_dir=data_dir / "chesscom" / "games",
    )


_cached: Settings | None = None


def get_settings() -> Settings:
    global _cached
    if _cached is None:
        _cached = build_settings()
    return _cached


def reset_settings() -> None:
    """Force a re-read after changing the environment (tests, dev page)."""
    global _cached
    _cached = None
