"""The release build: one app version (`chess_tutor.__version__`) that the tag must match, the pinned Stockfish download,
the leak check that keeps personal files out of the zip, and the zip and notes the workflow publishes."""
from __future__ import annotations

import importlib.util
import io
import re
import tempfile
import unittest
import zipfile
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

from chess_tutor import __version__
from chess_tutor.desktop import main as desktop_main

REPO = Path(__file__).resolve().parents[2]


def _load(name: str):
    spec = importlib.util.spec_from_file_location(name, REPO / "packaging" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


release = _load("release")
leak_check = _load("leak_check")
fetch_stockfish = _load("fetch_stockfish")
licences = _load("licences")


class VersionTests(unittest.TestCase):
    def test_the_version_is_plain_semver_and_read_from_the_package(self):
        self.assertRegex(__version__, r"^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)$")
        self.assertEqual(release.read_version(), __version__)

    def test_read_version_rejects_other_shapes(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "__init__.py"
            for bad in ("1.2", "v1.2.3", "1.2.3-rc1", "01.2.3"):
                path.write_text(f'__version__ = "{bad}"\n', encoding="utf-8")
                with self.assertRaises(ValueError, msg=bad):
                    release.read_version(path)
            path.write_text("VERSION = '1.2.3'\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                release.read_version(path)

    def test_the_tag_must_be_v_plus_the_version(self):
        release.check_tag("v1.2.3", "1.2.3")
        for tag in ("1.2.3", "v1.2.4", "v1.2.3-rc1", "v1.2", "release-1.2.3"):
            with self.assertRaises(ValueError, msg=tag):
                release.check_tag(tag, "1.2.3")

    def test_the_app_and_the_launcher_report_the_version(self):
        from chess_tutor.api.app import create_app
        from tests.api_harness import fresh_settings

        self.assertEqual(create_app(fresh_settings()).version, __version__)
        with self.assertRaises(SystemExit), redirect_stdout(io.StringIO()) as out:
            desktop_main(["--version"])
        self.assertEqual(out.getvalue().strip(), f"chess-tutor {__version__}")

    def test_artifact_name(self):
        self.assertEqual(release.artifact_name("1.2.3"), "chess-tutor-1.2.3-windows-x64")


class BuildRequirementsTests(unittest.TestCase):
    def test_the_bundled_anthropic_sdk_is_the_pinned_one(self):
        def pin(path: Path) -> str:
            match = re.search(r"anthropic==([\w.]+)", path.read_text(encoding="utf-8"))
            self.assertIsNotNone(match, path)
            return match.group(1)

        self.assertEqual(pin(REPO / "packaging" / "requirements.txt"), pin(REPO / "backend" / "requirements.txt"))


class ReleaseNotesTests(unittest.TestCase):
    def test_the_changelog_has_a_section_for_the_current_version(self):
        notes = release.release_notes(
            __version__, release.CHANGELOG.read_text(encoding="utf-8"),
            release.NOTES_TEMPLATE.read_text(encoding="utf-8"), fetch_stockfish.load_lock())
        self.assertIn(f"chess-tutor-{__version__}-windows-x64.zip", notes)
        self.assertIn("SHA256SUMS.txt", notes)
        self.assertNotIn("{", notes)

    def test_changelog_section_stops_at_the_next_heading(self):
        text = "# Changelog\n\n## 1.1.0\n\n- new\n\n## 1.0.0\n\n- old\n"
        self.assertEqual(release.changelog_section(text, "1.1.0"), "- new")
        self.assertEqual(release.changelog_section(text, "1.0.0"), "- old")
        with self.assertRaises(ValueError):
            release.changelog_section(text, "1.2.0")
        with self.assertRaises(ValueError):
            release.changelog_section("## 1.2.0\n\n## 1.1.0\n- x\n", "1.2.0")


class ZipTests(unittest.TestCase):
    def test_zip_has_one_top_folder_and_the_sums_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            (dist / "_internal").mkdir(parents=True)
            (dist / "chess-tutor.exe").write_bytes(b"MZ")
            (dist / "_internal" / "lib.dll").write_bytes(b"x")
            out = Path(tmp) / "assets"
            target = release.make_zip(dist, out, "1.2.3")
            (out / "source.tar.gz").write_bytes(b"src")
            sums = release.write_sums(out)
            with zipfile.ZipFile(target) as zf:
                self.assertEqual(sorted(zf.namelist()),
                                 ["chess-tutor-1.2.3/_internal/lib.dll", "chess-tutor-1.2.3/chess-tutor.exe"])
            lines = sums.read_text(encoding="utf-8").splitlines()
            self.assertEqual([line.split("  ")[1] for line in lines],
                             ["chess-tutor-1.2.3-windows-x64.zip", "source.tar.gz"])
            self.assertEqual(lines[0].split("  ")[0], release.sha256(target))


class StockfishLockTests(unittest.TestCase):
    def test_the_lock_pins_an_official_release_and_its_source(self):
        lock = fetch_stockfish.load_lock()
        tag = lock["tag"]
        self.assertEqual(lock["binary"]["url"], "https://github.com/official-stockfish/Stockfish/releases/download/"
                         f"{tag}/stockfish-windows-x86-64-universal.zip")
        self.assertEqual(lock["source"]["url"],
                         f"https://github.com/official-stockfish/Stockfish/archive/refs/tags/{tag}.tar.gz")
        for part in ("binary", "source"):
            self.assertRegex(lock[part]["sha256"], r"^[0-9a-f]{64}$")
        # The app looks for this path first (docs/CONFIGURATION.md, "Engine").
        self.assertIn("stockfish/stockfish-windows-x86-64-universal.exe", fetch_stockfish.EXPECTED)

    def test_a_wrong_hash_stops(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "f.zip"
            path.write_bytes(b"abc")
            fetch_stockfish.verify(path, "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad")
            with self.assertRaises(SystemExit):
                fetch_stockfish.verify(path, "0" * 64)

    def test_unpack_refuses_members_outside_the_target(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "evil.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr("../outside.txt", "x")
            target = Path(tmp) / "target"
            target.mkdir()
            with self.assertRaises(SystemExit):
                fetch_stockfish.unpack(archive, target)
            self.assertFalse((Path(tmp) / "outside.txt").exists())

    def test_unpack_requires_the_binary_licence_and_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            archive = Path(tmp) / "sf.zip"
            with zipfile.ZipFile(archive, "w") as zf:
                for name in fetch_stockfish.EXPECTED:
                    zf.writestr(name, "x")
            target = Path(tmp) / "target"
            fetch_stockfish.unpack(archive, target)
            self.assertTrue((target / fetch_stockfish.EXPECTED[0]).is_file())
            with zipfile.ZipFile(archive, "w") as zf:
                zf.writestr(fetch_stockfish.EXPECTED[0], "x")
            with self.assertRaises(SystemExit):
                fetch_stockfish.unpack(archive, Path(tmp) / "other")


class LicenceTests(unittest.TestCase):
    def test_top_level_names_of_modules_and_binaries(self):
        toc = [("chess.pgn", "x", "PYMODULE"), ("pydantic_core\\_pydantic_core.cp311-win_amd64.pyd", "x", "EXTENSION"),
               ("_cffi_backend.cp311-win_amd64.pyd", "x", "EXTENSION")]
        self.assertEqual(licences.top_level_names(toc), {"chess", "pydantic_core", "_cffi_backend"})

    def test_a_bundled_distribution_brings_its_licence_text(self):
        datas, missing = licences.licence_datas({"chess", "no_such_module"})
        chess = [dest for dest, _src, kind in datas if dest.startswith("licenses/chess/") and kind == "DATA"]
        self.assertTrue(chess, datas)
        self.assertNotIn("chess", missing)
        self.assertTrue(all(Path(src).is_file() for _dest, src, _kind in datas))


class LeakCheckTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dist = Path(tmp.name) / "dist"
        self.samples = Path(tmp.name) / "samples"
        self.samples.mkdir()
        (self.samples / "sample.pgn").write_text('[Event "Sample"]\n\n1. e4 *\n', encoding="utf-8")
        for rel in ("chess-tutor.exe", "_internal/webview/lib/x.dll", "_internal/chess_tutor/api/app.pyc",
                    "frontend/dist/index.html", "tools/stockfish/stockfish/src/Makefile"):
            self.add(rel)
        self.add(".env", "CHESS_TUTOR_LOCALE=en\n")

    def add(self, rel: str, text: str = "x") -> None:
        path = self.dist / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def found(self) -> list[str]:
        return leak_check.findings(self.dist, self.samples)

    def test_a_clean_build_passes(self):
        self.assertEqual(self.found(), [])
        with redirect_stdout(io.StringIO()):
            self.assertEqual(leak_check.main([str(self.dist)]), 0)

    def test_env_with_anything_but_the_locale_line_fails(self):
        self.add(".env", "CHESS_TUTOR_LOCALE=en\nANTHROPIC_API_KEY=sk-x\n")
        self.assertEqual(self.found(), [".env: holds more than the CHESS_TUTOR_LOCALE line"])

    def test_env_files_elsewhere_fail(self):
        self.add("_internal/.env", "CHESS_TUTOR_LOCALE=en\n")
        self.add(".env.local", "VITE_LOCALE=ko\n")
        self.assertEqual(self.found(), [".env.local: env file outside the root", "_internal/.env: env file outside the root"])

    def test_app_data_and_private_material_fail(self):
        self.add("data/tutor.db")
        self.add("data/app_settings.json", "{}")
        self.add("secrets.json", "{}")
        self.add("private/bench/rows.json", "[]")
        self.add("webview/EBWebView/Local State", "{}")
        self.add("_internal/cache.sqlite3")
        found = self.found()
        for expected in ("data/: app data or private folder", "data/tutor.db: database file",
                         "data/app_settings.json: settings or secrets file", "secrets.json: settings or secrets file",
                         "private/: app data or private folder", "webview/: app data or private folder",
                         "_internal/cache.sqlite3: database file"):
            self.assertIn(expected, found)
        with redirect_stderr(io.StringIO()) as err:
            self.assertEqual(leak_check.main([str(self.dist)]), 1)
        self.assertIn("leak: secrets.json", err.getvalue())

    def test_only_the_shipped_sample_pgns_pass(self):
        self.add("docs/samples/sample.pgn", '[Event "Sample"]\n\n1. e4 *\n')
        self.assertEqual(self.found(), [])
        self.add("games/mine.PGN", '[Event "Mine"]\n\n1. d4 *\n')
        self.assertEqual(self.found(), ["games/mine.PGN: PGN that is not a shipped sample"])

    def test_the_real_samples_are_allowed(self):
        self.assertTrue(leak_check.sample_digests())


if __name__ == "__main__":
    unittest.main()
