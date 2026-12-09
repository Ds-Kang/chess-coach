"""The exe build (`packaging/build_exe.py`) ships the licence and the third-party notices next to the exe, and gives the
UI and the server the same language (`--locale`)."""
from __future__ import annotations

import importlib.util
import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]


def _load_build_exe():
    spec = importlib.util.spec_from_file_location("build_exe", REPO / "packaging" / "build_exe.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


build_exe = _load_build_exe()


class PlaceNoticesTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.out = self.repo / "dist" / "chess-tutor"
        (self.repo / "packaging").mkdir(parents=True)
        (self.out / "tools" / "stockfish").mkdir(parents=True)
        (self.repo / "LICENSE").write_text("GPL text", encoding="utf-8")
        (self.repo / "packaging" / "THIRD_PARTY_NOTICES.txt").write_text("notices", encoding="utf-8")

    def place(self) -> str:
        buf = io.StringIO()
        with redirect_stdout(buf):
            build_exe.place_notices(self.repo, self.out)
        return buf.getvalue()

    def test_copies_licence_and_notices_next_to_the_exe(self):
        (self.out / "tools" / "stockfish" / "Copying.txt").write_text("GPL", encoding="utf-8")
        log = self.place()
        self.assertEqual((self.out / "LICENSE").read_text(encoding="utf-8"), "GPL text")
        self.assertEqual((self.out / "THIRD_PARTY_NOTICES.txt").read_text(encoding="utf-8"), "notices")
        self.assertNotIn("warning", log)

    def test_missing_licence_stops_the_build(self):
        (self.repo / "LICENSE").unlink()
        with self.assertRaises(SystemExit) as ctx:
            self.place()
        self.assertIn("LICENSE is missing", str(ctx.exception.code))
        self.assertFalse((self.out / "THIRD_PARTY_NOTICES.txt").exists())

    def test_missing_notices_stops_the_build(self):
        (self.repo / "packaging" / "THIRD_PARTY_NOTICES.txt").unlink()
        with self.assertRaises(SystemExit):
            self.place()

    def test_warns_when_the_engine_has_no_licence_file(self):
        self.assertIn("warning: no licence file", self.place())

    def test_repo_has_the_files_the_build_ships(self):
        self.assertEqual([p.name for p in build_exe.notice_files(REPO)], ["LICENSE", "THIRD_PARTY_NOTICES.txt"])


class LocaleTests(unittest.TestCase):
    """`--locale` picks the UI pack and the server pack: the dist must carry that pack, and the `.env` next to the exe
    selects the same one on the server."""

    def test_the_choices_are_packs_on_both_sides_and_the_default_is_the_app_default(self):
        from chess_tutor import locales
        frontend = REPO / "frontend" / "src" / "i18n"
        for tag in build_exe.LOCALES:
            with self.subTest(locale=tag):
                self.assertTrue((frontend / tag / "index.ts").is_file())
                self.assertEqual(locales.get_pack(tag).TAG, tag)
        self.assertEqual(build_exe.LOCALES[0], locales.DEFAULT_LOCALE)

    def test_reads_the_language_of_a_frontend_build(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        index = Path(tmp.name) / "index.html"
        index.write_text('<!doctype html>\n<html lang="ko">\n<head></head></html>', encoding="utf-8")
        self.assertEqual(build_exe.built_locale(index), "ko")
        index.write_text("<html><head></head></html>", encoding="utf-8")
        self.assertIsNone(build_exe.built_locale(index))

    def test_the_exe_folder_env_selects_the_server_pack(self):
        from chess_tutor import config
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name)
        with redirect_stdout(io.StringIO()):
            build_exe.write_locale_env(out, "ko")
        self.assertEqual((out / ".env").read_text(encoding="utf-8"), "CHESS_TUTOR_LOCALE=ko\n")
        with mock.patch.dict(os.environ, clear=True):
            config.load_env(out / ".env")
            self.assertEqual(os.environ["CHESS_TUTOR_LOCALE"], "ko")


if __name__ == "__main__":
    unittest.main()
