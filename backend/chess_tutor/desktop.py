"""Desktop launcher (the PyInstaller entry point): serves the app on a local port and opens a pywebview window, or the
browser (`--browser`, or without pywebview). Loopback hosts only: the API has no authentication and LLM calls are open.
One Ctrl+C ends it within `GRACEFUL_SHUTDOWN_S`; without a deadline uvicorn waits forever for SSE streams and a second
Ctrl+C skips the lifespan shutdown and orphans every engine."""
from __future__ import annotations

import argparse
import logging
import os
import socket
import sys
import threading
import webbrowser
from pathlib import Path

from . import __version__

log =logging.getLogger("chess_tutor.desktop")

GRACEFUL_SHUTDOWN_S = 3

APP_USER_MODEL_ID = "chess-coach.desktop"
"""Windows groups taskbar buttons by this id; without it a source run is grouped under python.exe with its icon."""

PREFERRED_PORT = 17630
"""Tried first, because web storage (theme, board prefs) is per origin; any free port if it is taken."""


def free_port(preferred: int = 0) -> int:
    """`preferred` if it is free, else a free port from the OS."""
    if preferred:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                s.bind(("127.0.0.1", preferred))
                return preferred
            except OSError:
                log.warning("Port %d is already in use. Looking for a free port.", preferred)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def open_when_ready(url: str, port: int, timeout: float = 30.0) -> None:
    """Wait until the server accepts connections, then open the browser (earlier shows a blank page)."""
    import time

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.5):
                break
        except OSError:
            time.sleep(0.2)
    else:
        log.error("The server did not start within %.0f s. Not opening the browser.", timeout)
        return
    log.info("Opening the browser: %s", url)
    webbrowser.open(url)


WEBVIEW2_ARGS_ENV = "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS"
PYWEBVIEW_WEBVIEW2_ARGS = "--disable-features=ElasticOverscroll"
"""What pywebview passes itself; the environment variable replaces its arguments, so they are repeated here."""
WEBVIEW_LANGS = {"en": "en-US", "ko": "ko-KR"}


def set_webview_language(locale_tag: str) -> None:
    """Start WebView2 in the app's language. Native controls such as date inputs otherwise follow the Windows display
    language. An existing `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` is left alone."""
    if sys.platform != "win32" or os.environ.get(WEBVIEW2_ARGS_ENV):
        return
    lang = WEBVIEW_LANGS.get(locale_tag.split("-")[0].lower(), "en-US")
    os.environ[WEBVIEW2_ARGS_ENV] = f"{PYWEBVIEW_WEBVIEW2_ARGS} --lang={lang}"


def window_icon(repo_root: Path) -> str | None:
    """The .ico for the window when run from source; None in the exe, whose window takes the embedded icon."""
    if getattr(sys, "frozen", False):
        return None
    ico = repo_root / "packaging" / "chess-tutor.ico"
    return str(ico) if ico.is_file() else None


def set_app_user_model_id() -> None:
    """Give the process its own taskbar identity on Windows, so the taskbar shows the window's icon."""
    if sys.platform != "win32":
        return
    try:
        import ctypes

        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_USER_MODEL_ID)
    except (AttributeError, OSError) as exc:
        log.debug("Could not set the AppUserModelID: %s", exc)


def run_in_window(webview, server, url: str, port: int, storage_path: str | None = None,
                  icon: str | None = None) -> None:
    """Serve in a thread and show the window on the main thread (GUI loops need it). Closing the window asks uvicorn to
    exit so the lifespan shutdown still closes the engines."""
    import time

    t = threading.Thread(target=server.run, daemon=True)
    t.start()
    deadline = time.monotonic() + 30.0
    while not server.started and t.is_alive() and time.monotonic() < deadline:
        time.sleep(0.1)
    if not server.started:
        log.error("The server did not start. Not opening the window.")
        server.should_exit = True
        t.join(GRACEFUL_SHUTDOWN_S + 2)
        return
    webview.create_window("Chess Coach", url, width=1360, height=900, min_size=(900, 600))
    try:
        # pywebview starts in private mode by default, which drops localStorage on every launch.
        set_app_user_model_id()
        webview.start(private_mode=False, storage_path=storage_path, icon=icon)
    finally:
        server.should_exit = True
        t.join(GRACEFUL_SHUTDOWN_S + 2)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="chess-tutor", description="Chess Coach desktop launcher")
    ap.add_argument("--port", type=int, default=0,
                    help=f"Port to try first (default {PREFERRED_PORT}); a free port is picked if it is taken.")
    ap.add_argument("--host", default="127.0.0.1",
                    help="Default 127.0.0.1. Only loopback hosts (127.0.0.1, localhost, ::1) are accepted; external exposure is blocked.")
    ap.add_argument("--no-open", action="store_true", help="Do not open a window or the browser.")
    ap.add_argument("--browser", action="store_true", help="Use the default browser instead of an app window.")
    ap.add_argument("--log-level", default="info")
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    args = ap.parse_args(argv)

    logging.basicConfig(level=args.log_level.upper(), format="%(levelname)s %(name)s: %(message)s")

    # Heavy imports come after argument parsing so --help is fast.
    import uvicorn

    from .api.app import ALLOWED_HOSTS, create_app
    from .settings import get_settings

    # The same list as the Hosts the app accepts; any other address would make every browser request 400.
    if args.host.strip().strip("[]").lower() not in ALLOWED_HOSTS:
        log.error("--host %s: only loopback (%s) is allowed. This app's API has no authentication (LLM calls included), "
                  "so on the LAN anyone on the same network could use it.", args.host, ", ".join(sorted(ALLOWED_HOSTS)))
        return 2

    settings = get_settings()
    if not settings.has_frontend_build:
        log.error("frontend/dist/index.html is missing. Run `npm run build` first, or the bundle is broken.")
        log.error("Path treated as the root: %s", settings.repo_root)
        return 2

    port = free_port(args.port or PREFERRED_PORT)
    url = f"http://{args.host}:{port}/"

    window = None
    if not args.no_open and not args.browser:
        try:
            import webview as window
        except ImportError:
            log.warning("pywebview is not installed. Opening the browser instead.")

    if window is not None:
        from .locales import active_locale

        set_webview_language(active_locale())

    if not args.no_open and window is None:
        threading.Thread(target=open_when_ready, args=(url, port), daemon=True).start()

    log.info("Chess Coach — %s", url)
    log.info("Assets: %s", settings.repo_root)
    log.info("Data: %s", settings.data_root)
    log.info("Press Ctrl+C in this window to stop.")

    config = uvicorn.Config(create_app(settings), host=args.host, port=port, log_level=args.log_level,
                            timeout_graceful_shutdown=GRACEFUL_SHUTDOWN_S)
    server = uvicorn.Server(config)
    try:
        if window is None:
            server.run()
        else:
            run_in_window(window, server, url, port, str(settings.data_root / "webview"),
                          icon=window_icon(settings.repo_root))
    except KeyboardInterrupt:
        log.info("Shutting down.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
