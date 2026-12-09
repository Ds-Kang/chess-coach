"""Settings page routes: the stored file, keys never read back, `.env` fallback, provider choice reaching `get_llm()`,
and the connection test (httpx is patched)."""
from __future__ import annotations

import json
import os
import unittest
from unittest import mock

import httpx

from tests.api_harness import fresh_settings, open_client

from chess_tutor import app_settings  # noqa: E402
from chess_tutor.api import settings as settings_api  # noqa: E402
from chess_tutor.llm import LLMError, factory  # noqa: E402

CLEAN_ENV = {"LLM_PROVIDER": "ollama", "LLM_MODEL": "", "ANTHROPIC_API_KEY": "", "GEMINI_API_KEY": "",
             "OPENAI_API_KEY": ""}


class SettingsApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.settings = fresh_settings()
        self.c = open_client(self, self.settings, patches=(
            mock.patch.dict(os.environ, CLEAN_ENV),
            mock.patch("chess_tutor.app_settings.load_env"), mock.patch("chess_tutor.llm.factory.load_env"),
            mock.patch("chess_tutor.api.settings.load_env")))

    def test_defaults_come_from_env(self) -> None:
        view = self.c.get("/api/settings").json()
        self.assertTrue(view["auto_sync"])
        self.assertEqual(view["llm"], {"provider": "ollama", "model": None, "source": "env", "removed": None})
        self.assertEqual({p["id"] for p in view["providers"]}, set(app_settings.PROVIDERS))

    def test_auto_sync_and_provider_persist(self) -> None:
        view = self.c.post("/api/settings", json={"auto_sync": False, "provider": "gemini",
                                                   "model": "gemini-x"}).json()
        self.assertFalse(view["auto_sync"])
        self.assertEqual(view["llm"], {"provider": "gemini", "model": "gemini-x", "source": "settings",
                                       "removed": None})
        stored = json.loads(app_settings.settings_path().read_text(encoding="utf-8"))
        self.assertFalse(stored["auto_sync"])
        back = self.c.post("/api/settings", json={"use_env": True}).json()
        self.assertEqual(back["llm"]["source"], "env")
        self.assertFalse(back["auto_sync"])

    def test_unknown_provider_is_400(self) -> None:
        r = self.c.post("/api/settings", json={"provider": "nope"})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "bad_provider"))
        r = self.c.post("/api/settings/keys/ollama", json={"key": "x"})
        self.assertEqual(r.status_code, 400)

    def test_key_is_never_read_back(self) -> None:
        secret = "sk-test-0123456789abcd"
        view = self.c.post("/api/settings/keys/openai", json={"key": secret}).json()
        openai = next(p for p in view["providers"] if p["id"] == "openai")
        self.assertEqual((openai["key_set"], openai["key_source"], openai["key_hint"]), (True, "settings", "abcd"))
        self.assertNotIn(secret, json.dumps(view))
        self.assertNotIn(secret, self.c.get("/api/settings").text)
        # Keys live in their own file, never next to the plain settings, and not in clear text on Windows.
        self.assertFalse(app_settings.settings_path().exists()
                         and secret in app_settings.settings_path().read_text(encoding="utf-8"))
        sealed = app_settings.secrets_path().read_text(encoding="utf-8")
        if os.name == "nt":
            self.assertNotIn(secret, sealed)
            self.assertIn("dpapi:", sealed)
        self.assertEqual(app_settings.api_key("openai"), secret)
        view = self.c.post("/api/settings/keys/openai", json={"key": ""}).json()
        self.assertFalse(next(p for p in view["providers"] if p["id"] == "openai")["key_set"])

    def test_env_key_is_reported_as_env(self) -> None:
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "AIza-from-env-key-9999"}):
            view = self.c.get("/api/settings").json()
        gemini = next(p for p in view["providers"] if p["id"] == "gemini")
        self.assertEqual((gemini["key_source"], gemini["key_hint"]), ("env", "9999"))

    def test_choice_reaches_get_llm(self) -> None:
        self.c.post("/api/settings/keys/openai", json={"key": "sk-typed-key-0000"})
        self.c.post("/api/settings", json={"provider": "openai", "model": "gpt-test"})
        llm = factory.get_llm()
        self.assertEqual((llm.provider, llm.model, llm.base_url), ("openai", "gpt-test", "https://api.openai.com/v1"))
        self.assertEqual(llm.api_key, "sk-typed-key-0000")

    def test_ollama_thinks_only_when_asked(self) -> None:
        with mock.patch.dict(os.environ, {}):
            os.environ.pop("OLLAMA_THINK", None)
            self.assertIs(factory.get_llm("ollama").think, False)
            os.environ["OLLAMA_THINK"] = "true"
            self.assertIs(factory.get_llm("ollama").think, True)

    def test_connection_test_lists_models_without_a_key_leak(self) -> None:
        self.c.post("/api/settings/keys/openai", json={"key": "sk-typed-key-0000"})
        seen = {}

        def fake_get(url, headers=None, timeout=None):
            seen.update(url=url, headers=headers)
            return httpx.Response(200, json={"data": [{"id": "gpt-b"}, {"id": "gpt-a"},
                                                      {"id": "text-embedding-3"}]})

        with mock.patch.object(settings_api.httpx, "get", side_effect=fake_get):
            r = self.c.post("/api/settings/test/openai").json()
        self.assertEqual((r["ok"], r["models"]), (True, ["gpt-a", "gpt-b"]))
        self.assertEqual(seen["url"], "https://api.openai.com/v1/models")

    def test_connection_test_errors(self) -> None:
        r = self.c.post("/api/settings/test/anthropic").json()
        self.assertEqual((r["ok"], r["models"]), (False, []))
        self.c.post("/api/settings/keys/anthropic", json={"key": "sk-ant-bad-key-1111"})
        with mock.patch.object(settings_api.httpx, "get", return_value=httpx.Response(401)):
            self.assertFalse(self.c.post("/api/settings/test/anthropic").json()["ok"])
        with mock.patch.object(settings_api.httpx, "get", side_effect=httpx.ConnectError("x")):
            self.assertFalse(self.c.post("/api/settings/test/anthropic").json()["ok"])

    def _save_raw(self, llm: dict) -> None:
        app_settings.settings_path().parent.mkdir(parents=True, exist_ok=True)
        app_settings.settings_path().write_text(json.dumps({"auto_sync": True, "llm": llm}), encoding="utf-8")

    def _removed_error(self) -> LLMError:
        with self.assertRaises(LLMError) as ctx:
            factory.get_llm()
        return ctx.exception

    def test_removed_provider_is_refused(self) -> None:
        r = self.c.post("/api/settings", json={"provider": "claude_code"})
        self.assertEqual((r.status_code, r.json()["code"]), (400, "bad_provider"))
        self.assertEqual(self.c.post("/api/settings/test/claude_code").status_code, 400)
        self.assertNotIn("claude_code", {p["id"] for p in self.c.get("/api/settings").json()["providers"]})
        with self.assertRaises(LLMError) as ctx:
            factory.get_llm("claude_code")
        self.assertEqual(ctx.exception.key, "llm.provider_removed")

    def test_stale_saved_choice_names_the_removed_provider(self) -> None:
        self._save_raw({"provider": "claude_code", "model": "haiku"})
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": ""}):
            view = self.c.get("/api/settings").json()
            self.assertEqual(view["llm"], {"provider": None, "model": None, "source": "env", "removed": "claude_code"})
            error = self._removed_error()
            self.assertEqual(error.key, "llm.provider_removed")
            self.assertEqual(str(error), "Claude Code 옵션은 없어졌어요. 설정에서 Claude (API 키)를 고르고 "
                                         "Anthropic API 키를 넣어 주세요.")
            # An unrelated change keeps the note; picking a provider clears it.
            self.assertEqual(self.c.post("/api/settings", json={"auto_sync": False}).json()["llm"]["removed"],
                             "claude_code")
            view = self.c.post("/api/settings", json={"provider": "anthropic"}).json()
        self.assertEqual(view["llm"], {"provider": "anthropic", "model": None, "source": "settings", "removed": None})
        self.assertNotIn("claude_code", app_settings.settings_path().read_text(encoding="utf-8"))

    def test_stale_saved_choice_yields_to_a_provider_named_in_env(self) -> None:
        self._save_raw({"provider": "claude_code", "model": None})
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "ollama", "LLM_MODEL": "m"}):
            view = self.c.get("/api/settings").json()
            llm = factory.get_llm()
            back = self.c.post("/api/settings", json={"use_env": True}).json()
        self.assertEqual(view["llm"], {"provider": "ollama", "model": "m", "source": "env", "removed": "claude_code"})
        self.assertEqual((llm.provider, llm.model), ("ollama", "m"))
        self.assertIsNone(back["llm"]["removed"])

    def test_stale_env_provider_names_the_removed_provider(self) -> None:
        with mock.patch.dict(os.environ, {"LLM_PROVIDER": "claude_code", "LLM_MODEL": "haiku"}):
            view = self.c.get("/api/settings").json()
            self.assertEqual(view["llm"], {"provider": None, "model": None, "source": "env", "removed": "claude_code"})
            self.assertEqual(self._removed_error().key, "llm.provider_removed")
            # A choice on the page wins over the stale .env value.
            self.c.post("/api/settings", json={"provider": "ollama"})
            self.assertEqual(factory.get_llm().provider, "ollama")

    def test_appearance_persists_and_is_sanitised(self) -> None:
        empty = {"preset": None, "bg": None, "board": None, "accent": None}
        self.assertEqual(self.c.get("/api/settings").json()["appearance"], empty)
        view = self.c.post("/api/settings", json={"appearance": {"preset": "garden", "bg": "paper", "board": None,
                                                                  "accent": "Not An Id!"}}).json()
        self.assertEqual(view["appearance"], {"preset": "garden", "bg": "paper", "board": None, "accent": None})
        # Other changes keep it; a new choice replaces it whole.
        self.assertEqual(self.c.post("/api/settings", json={"auto_sync": False}).json()["appearance"]["bg"], "paper")
        view = self.c.post("/api/settings", json={"appearance": {"preset": "night"}}).json()
        self.assertEqual(view["appearance"], {**empty, "preset": "night"})
        stored = json.loads(app_settings.settings_path().read_text(encoding="utf-8"))
        self.assertEqual(stored["appearance"]["preset"], "night")

    def test_broken_file_reads_as_defaults(self) -> None:
        app_settings.settings_path().write_text("{not json", encoding="utf-8")
        self.assertTrue(self.c.get("/api/settings").json()["auto_sync"])


if __name__ == "__main__":
    unittest.main()
