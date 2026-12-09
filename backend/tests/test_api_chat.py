"""Chat's fake-LLM wiring: with the dev tools and the simulator on, `get_llm()` is never called."""
from __future__ import annotations

import unittest
from unittest import mock

from tests.api_harness import open_chat, sse_json

from fastapi.testclient import TestClient  # noqa: E402

from chess_tutor import db  # noqa: E402
from chess_tutor.api import chat as chat_routes  # noqa: E402
from chess_tutor.dev import sim  # noqa: E402
from chess_tutor.llm import LLMError  # noqa: E402


class FakeLlmTest(unittest.TestCase):
    def open(self, *, dev: bool) -> TestClient:
        client, self.session_id = open_chat(self, dev=dev, patches=(
            mock.patch.object(chat_routes, "render_template_event", lambda *_a: {"text": "템플릿 답"}),
            mock.patch.object(chat_routes, "verify", lambda *_a, **_k: {"ok": True}),
        ))
        return client

    def ask(self, client: TestClient) -> list[tuple[str, dict]]:
        r = client.post(f"/api/chat/sessions/{self.session_id}/messages", json={"text": "왜 나빠?"})
        self.assertEqual(r.status_code, 200, r.text)
        return sse_json(r.text)

    def setUp(self) -> None:
        sim.update(fake_llm={"enabled": True, "ttft_ms": 0, "gap_ms": 0, "fail_after": 0, "chunk_chars": 0})
        self.addCleanup(sim.clear)

    def test_fake_mode_never_calls_get_llm(self) -> None:
        client = self.open(dev=True)
        with mock.patch.object(chat_routes, "get_llm", side_effect=AssertionError("LLM을 불렀다")) as get_llm:
            events = self.ask(client)
        get_llm.assert_not_called()
        names = [name for name, _ in events]
        self.assertNotIn("error", names)
        self.assertEqual(names[0], "open")
        self.assertEqual(names[-1], "done")
        answer = "".join(data["text"] for name, data in events if name == "delta")
        self.assertTrue(answer)
        saved = db.query("SELECT provider, content FROM messages WHERE session_id=? ORDER BY created_at, rowid",
                         (self.session_id,))
        self.assertEqual(saved[-1]["provider"], "dev_sim")
        self.assertEqual(saved[-1]["content"], answer.strip())

    def test_fake_break_is_reported_like_a_provider_failure(self) -> None:
        sim.update(fake_llm={"fail_after": 1})
        client = self.open(dev=True)
        with mock.patch.object(chat_routes, "get_llm", side_effect=AssertionError("LLM을 불렀다")):
            events = self.ask(client)
        errors = [data for name, data in events if name == "error"]
        self.assertEqual(errors[0]["code"], "llm_failed")
        self.assertIn("fail_after", errors[0]["message"])
        self.assertEqual(events[-1][0], "done")

    def test_without_dev_tools_the_real_provider_is_used(self) -> None:
        client = self.open(dev=False)
        with mock.patch.object(chat_routes, "get_llm", side_effect=LLMError("제공자 없음")) as get_llm:
            events = self.ask(client)
        get_llm.assert_called_once()
        self.assertIn(("error", {"code": "llm_failed", "message": "제공자 없음"}), events)

    def test_a_removed_provider_in_env_gets_the_removed_message(self) -> None:
        client = self.open(dev=False)
        with mock.patch.dict("os.environ", {"LLM_PROVIDER": "claude_code"}), \
                mock.patch("chess_tutor.app_settings.load_env"), mock.patch("chess_tutor.llm.factory.load_env"):
            events = self.ask(client)
        self.assertIn(("error", {"code": "llm_failed", "message": "Claude Code 옵션은 없어졌어요. 설정에서 Claude (API 키)를 "
                                                               "고르고 Anthropic API 키를 넣어 주세요."}), events)
        self.assertEqual(events[-1][0], "done")


if __name__ == "__main__":
    unittest.main()
