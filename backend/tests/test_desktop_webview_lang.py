"""The desktop window starts WebView2 in the app's language, so native date inputs do not follow the Windows language."""
from __future__ import annotations

import os
import unittest
from unittest import mock

from chess_tutor import desktop

ENV = desktop.WEBVIEW2_ARGS_ENV


class WebviewLanguageTest(unittest.TestCase):
    def setUp(self) -> None:
        self.enterContext(mock.patch.dict(os.environ, {}, clear=False))
        os.environ.pop(ENV, None)
        self.enterContext(mock.patch.object(desktop.sys, "platform", "win32"))

    def test_english_by_default(self) -> None:
        desktop.set_webview_language("en")
        self.assertEqual(os.environ[ENV], f"{desktop.PYWEBVIEW_WEBVIEW2_ARGS} --lang=en-US")

    def test_korean_and_region_tags(self) -> None:
        desktop.set_webview_language("ko-KR")
        self.assertTrue(os.environ[ENV].endswith("--lang=ko-KR"))

    def test_unknown_tag_falls_back_to_english(self) -> None:
        desktop.set_webview_language("xx")
        self.assertTrue(os.environ[ENV].endswith("--lang=en-US"))

    def test_keeps_pywebviews_own_arguments(self) -> None:
        desktop.set_webview_language("en")
        self.assertIn("--disable-features=ElasticOverscroll", os.environ[ENV])

    def test_existing_value_wins(self) -> None:
        os.environ[ENV] = "--lang=fr-FR"
        desktop.set_webview_language("en")
        self.assertEqual(os.environ[ENV], "--lang=fr-FR")

    def test_other_platforms_untouched(self) -> None:
        with mock.patch.object(desktop.sys, "platform", "linux"):
            desktop.set_webview_language("en")
        self.assertNotIn(ENV, os.environ)


if __name__ == "__main__":
    unittest.main()
