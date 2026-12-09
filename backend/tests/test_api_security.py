"""Local-only boundary: Host check, cross-site refusal, UNC paths in the SPA fallback, security headers, the desktop
launcher, .env BOM."""
from __future__ import annotations

import dataclasses
import ntpath
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from tests.api_harness import (
    BASE_URL,
    FakeEngines,
    fresh_settings,
    insert_job_row,
    open_client,
    patch_engines,
)

from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor import config, desktop  # noqa: E402
from chess_tutor.api.app import ALLOWED_HOSTS, create_app  # noqa: E402


class HostAndSiteTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()
        self.enterContext(patch_engines(FakeEngines()))

    def client(self, app=None) -> TestClient:
        return self.enterContext(TestClient(app or create_app(self.settings), base_url=BASE_URL))

    def test_allowlist_is_loopback_only(self) -> None:
        self.assertEqual(ALLOWED_HOSTS, frozenset({"127.0.0.1", "localhost", "::1"}))

    def test_rebound_host_is_rejected_with_json(self) -> None:
        c = self.client()
        for host in ("attacker.example:8000", "attacker.example", "127.0.0.1.nip.io:8000", "testserver"):
            r = c.get("/api/games", headers={"host": host})
            self.assertEqual(r.status_code, 400, host)
            self.assertEqual(r.json()["code"], "bad_host")
            self.assertIn("message", r.json())
        # Non-API paths (SPA, root) are blocked too.
        self.assertEqual(c.get("/", headers={"host": "attacker.example"}).status_code, 400)

    def test_loopback_hosts_pass_any_port(self) -> None:
        c = self.client()
        for host in ("127.0.0.1", "127.0.0.1:61234", "localhost:5173", "LOCALHOST", "[::1]:8000"):
            self.assertEqual(c.get("/api/games", headers={"host": host}).status_code, 200, host)

    def test_cross_site_api_request_is_rejected(self) -> None:
        c = self.client()
        r = c.get("/api/games", headers={"sec-fetch-site": "cross-site"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.json()["code"], "cross_site")
        r = c.post("/api/games/import/pgn", content=b'{"pgn": "x"}',
                   headers={"sec-fetch-site": "cross-site", "content-type": "text/plain"})
        self.assertEqual(r.status_code, 403)

    def test_same_origin_same_site_none_and_missing_pass(self) -> None:
        c = self.client()
        for site in ("same-origin", "same-site", "none", None):
            headers = {"sec-fetch-site": site} if site else {}
            self.assertEqual(c.get("/api/games", headers=headers).status_code, 200, site)
        # The vite proxy (changeOrigin:false) passes the browser's Host through. To the browser it is same-origin.
        r = c.get("/api/games", headers={"host": "localhost:5173", "origin": "http://localhost:5173",
                                         "sec-fetch-site": "same-origin"})
        self.assertEqual(r.status_code, 200)

    def test_cross_site_non_api_navigation_is_not_blocked(self) -> None:
        c = self.client()
        self.assertEqual(c.get("/", headers={"sec-fetch-site": "cross-site"}).status_code, 200)

    def test_explicit_cors_origin_is_allowed_cross_site(self) -> None:
        with mock.patch.dict(os.environ, {"CHESS_TUTOR_ALLOW_ORIGINS": "http://localhost:3000"}):
            app = create_app(self.settings)
        c = self.client(app)
        ok = c.get("/api/games", headers={"sec-fetch-site": "cross-site", "origin": "http://localhost:3000"})
        self.assertEqual(ok.status_code, 200)
        bad = c.get("/api/games", headers={"sec-fetch-site": "cross-site", "origin": "https://evil.example"})
        self.assertEqual(bad.status_code, 403)

    def test_security_headers_on_every_response(self) -> None:
        c = self.client()
        for r in (c.get("/api/games"), c.get("/api/nope"),
                  c.get("/api/games", headers={"host": "evil.example"}),
                  c.get("/api/games", headers={"sec-fetch-site": "cross-site"})):
            self.assertEqual(r.headers.get("x-frame-options"), "DENY")
            self.assertEqual(r.headers.get("content-security-policy"), "frame-ancestors 'none'")
            self.assertEqual(r.headers.get("x-content-type-options"), "nosniff")

    def test_security_headers_do_not_break_sse(self) -> None:
        c = self.client()
        insert_job_row("job_old", "g1", "done")
        r = c.get("/api/jobs/job_old/events")
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.headers["content-type"].startswith("text/event-stream"))
        self.assertEqual(r.headers.get("x-frame-options"), "DENY")
        self.assertIn("event: snapshot", r.text)
        self.assertIn("event: done", r.text)


class SpaFallbackTest(unittest.TestCase):
    """Request paths must never reach the file system (UNC → SMB in particular)."""

    def setUp(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        dist = root / "frontend" / "dist"
        (dist / "assets").mkdir(parents=True)
        (dist / "index.html").write_text("<!doctype html><div id=root>INDEX</div>", encoding="utf-8")
        (dist / "favicon.svg").write_text("<svg>FAVICON</svg>", encoding="utf-8")
        (dist / "assets" / "app.js").write_text("console.log('APP')", encoding="utf-8")
        (root / "secret.txt").write_text("SECRET", encoding="utf-8")
        self.settings = fresh_settings(mode="prod", frontend_dist=dist)
        self.client = open_client(self, self.settings, engines=None)

    def test_normal_files_are_served(self) -> None:
        self.assertIn("FAVICON", self.client.get("/favicon.svg").text)
        self.assertIn("APP", self.client.get("/assets/app.js").text)
        self.assertIn("INDEX", self.client.get("/games/some-route").text)

    def test_root_files_are_revalidated_and_hashed_assets_are_immutable(self) -> None:
        for url in ("/", "/index.html", "/favicon.svg", "/games/some-route"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertEqual(r.headers.get("cache-control"), "no-cache", url)
            self.assertIn("etag", r.headers, url)
        r = self.client.get("/assets/app.js")
        self.assertEqual(r.headers.get("cache-control"), "public, max-age=31536000, immutable")
        self.assertNotIn("cache-control", self.client.get("/api/games").headers)

    def test_matching_etag_gets_304(self) -> None:
        for url in ("/favicon.svg", "/games/some-route", "/assets/app.js"):
            first = self.client.get(url)
            r = self.client.get(url, headers={"if-none-match": first.headers["etag"]})
            self.assertEqual(r.status_code, 304, url)
            self.assertEqual(r.content, b"", url)
            self.assertEqual(r.headers.get("cache-control"), first.headers["cache-control"], url)
            self.assertEqual(r.headers.get("etag"), first.headers["etag"], url)
            stale = self.client.get(url, headers={"if-none-match": '"stale"'})
            self.assertEqual(stale.status_code, 200, url)

    def test_unc_and_traversal_paths_never_touch_the_filesystem(self) -> None:
        touched: list[str] = []

        def guard(real):
            def wrapper(path, *args, **kwargs):
                text = os.fspath(path) if not isinstance(path, int) else ""
                if isinstance(text, bytes):
                    text = text.decode(errors="replace")
                if text.startswith(("\\\\", "//")):
                    touched.append(text)
                    raise OSError(53, "test: 원격 호스트에 닿을 뻔했다")
                return real(path, *args, **kwargs)
            return wrapper

        patches = [mock.patch("os.stat", guard(os.stat)), mock.patch("os.lstat", guard(os.lstat))]
        for name in ("_getfinalpathname", "_getfinalpathname_nonstrict", "_readlink_deep"):
            if hasattr(ntpath, name):
                patches.append(mock.patch.object(ntpath, name, guard(getattr(ntpath, name))))
        for p in patches:
            self.enterContext(p)

        for url in ("/%5C%5C127.0.0.1%5Cshare%5Cx.png", "/%5C%5Cattacker%5Cs%5Cx",
                    "/..%2F..%2Fsecret.txt", "/%2e%2e/%2e%2e/secret.txt", "/..%5C..%5Csecret.txt",
                    "/C:%5CWindows%5Cwin.ini"):
            r = self.client.get(url)
            self.assertEqual(r.status_code, 200, url)
            self.assertIn("INDEX", r.text, url)
            self.assertNotIn("SECRET", r.text, url)
        self.assertEqual(touched, [])


class DesktopLauncherTest(unittest.TestCase):
    """Loopback only, and the wait after Ctrl+C has a deadline."""

    def test_non_loopback_host_is_refused(self) -> None:
        with mock.patch("uvicorn.Server") as server:
            for host in ("0.0.0.0", "192.168.0.10", "::"):
                self.assertEqual(desktop.main(["--host", host, "--no-open", "--log-level", "critical"]),
                                 2, host)
            server.assert_not_called()

    def test_graceful_shutdown_has_a_deadline(self) -> None:
        dist = Path(self.enterContext(tempfile.TemporaryDirectory())) / "dist"
        dist.mkdir()
        (dist / "index.html").write_text("x", encoding="utf-8")
        settings = dataclasses.replace(fresh_settings(), frontend_dist=dist)
        with mock.patch("uvicorn.Server") as server, mock.patch("uvicorn.Config") as config, \
                mock.patch("chess_tutor.settings.get_settings", return_value=settings):
            self.assertEqual(desktop.main(["--no-open", "--log-level", "critical"]), 0)
        self.assertEqual(config.call_args.kwargs["timeout_graceful_shutdown"], desktop.GRACEFUL_SHUTDOWN_S)
        self.assertEqual(config.call_args.kwargs["host"], "127.0.0.1")
        server.return_value.run.assert_called_once()

    def test_window_closing_stops_the_server(self) -> None:
        server = mock.Mock(started=True)
        webview = mock.Mock()
        with mock.patch.object(desktop, "set_app_user_model_id") as app_id:
            desktop.run_in_window(webview, server, "http://127.0.0.1:1/", 1, "store", icon="app.ico")
        webview.create_window.assert_called_once()
        webview.start.assert_called_once_with(private_mode=False, storage_path="store", icon="app.ico")
        app_id.assert_called_once()
        self.assertTrue(server.should_exit)

    def test_window_icon_from_source_only(self) -> None:
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.assertIsNone(desktop.window_icon(root))
        (root / "packaging").mkdir()
        (root / "packaging" / "chess-tutor.ico").write_bytes(b"\0\0\1\0")
        self.assertEqual(desktop.window_icon(root), str(root / "packaging" / "chess-tutor.ico"))
        with mock.patch.object(desktop.sys, "frozen", True, create=True):
            self.assertIsNone(desktop.window_icon(root))

    def test_repo_icon_is_an_ico(self) -> None:
        ico = Path(__file__).resolve().parents[2] / "packaging" / "chess-tutor.ico"
        head = ico.read_bytes()[:6]
        self.assertEqual(head[:4], b"\0\0\1\0")
        self.assertGreaterEqual(int.from_bytes(head[4:6], "little"), 1)


class EnvBomTest(unittest.TestCase):
    """The first key of a BOM-prefixed .env written by PowerShell 5.1 is not lost."""

    def test_first_key_survives_bom(self) -> None:
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / ".env"
        path.write_text("CT_TEST_BOM_FIRST=one\nCT_TEST_BOM_SECOND=two\n", encoding="utf-8-sig")
        self.assertTrue(path.read_bytes().startswith(b"\xef\xbb\xbf"))
        keys = ("CT_TEST_BOM_FIRST", "CT_TEST_BOM_SECOND", "\ufeffCT_TEST_BOM_FIRST")
        self.addCleanup(lambda: [os.environ.pop(k, None) for k in keys])
        config.load_env(path)
        self.assertEqual(os.environ.get("CT_TEST_BOM_FIRST"), "one")
        self.assertEqual(os.environ.get("CT_TEST_BOM_SECOND"), "two")
        self.assertNotIn("\ufeffCT_TEST_BOM_FIRST", os.environ)


if __name__ == "__main__":
    unittest.main()
