"""Chat-chip opponent-move tokens: the client rule (`frontend/src/lib/opponentRoles.ts`) against the verifier (`_role_issues`).
The screen unions both and drops those chips, so a client misreading of my move would remove its SAN chip everywhere.
Verifier tokens must be client tokens too; client-only tokens are limited to the broad forms in the table. The TS runs
through `ts_harness.mjs` (that comparison is skipped without node)."""
from __future__ import annotations

import unittest

from chess_tutor.llm import verify as V
from chess_tutor.locales import lexicon
from tests.llm_sheets import PAWN_RACE, composed_sheet
from tests.ts_bridge import run_harness

# (locale, is the viewer the mover, sentence, expected client set, expected verifier set). PAWN_RACE: white Ke1 Ng1
# Pd4, black Ke8 Pd6.
ROWS: list[tuple[str, bool, str, list[str], list[str]]] = [
    # Only my moves: both must be empty
    ("ko", True, "Nf3는 상대의 위협을 막아요.", [], []),
    ("ko", True, "Nf3가 상대의 최선 응수를 막는 수예요.", [], []),
    ("ko", True, "최선은 Nf3예요. Nf3는 상대의 노림수를 미리 막아요.", [], []),
    ("ko", True, "Nf3가 내 최선이에요. 내가 둔 수 Nf3는 좋아요.", [], []),
    ("en", True, "Nf3 stops your opponent's threat.", [], []),
    ("en", True, "The best move is Nf3. Nf3 is your best move.", [], []),
    # Role word after the token — both say opponent move
    ("ko", True, "d5가 상대의 최선 응수예요.", ["d5"], ["d5"]),
    ("ko", True, "Ne2는 상대의 위협이에요.", ["Ne2"], ["Ne2"]),
    ("ko", True, "d5가 상대의 최선이에요.", ["d5"], ["d5"]),
    ("ko", True, "d5는 상대의 노림수다.", ["d5"], ["d5"]),
    ("en", True, "d5 is your opponent's best reply.", ["d5"], ["d5"]),
    ("en", True, "Ne2 is your opponent's threat.", ["Ne2"], ["Ne2"]),
    # Role word before the token
    ("ko", True, "상대의 위협은 d5예요.", ["d5"], ["d5"]),
    ("ko", True, "상대가 방금 d5를 뒀어요.", ["d5"], ["d5"]),
    ("en", True, "Your opponent's threat is d5.", ["d5"], ["d5"]),
    ("en", True, "For your opponent, d5 is the best move.", ["d5"], ["d5"]),
    ("en", True, "Your opponent just played d5.", ["d5"], ["d5"]),
    # Client only (broad forms where the verifier does not check roles)
    ("ko", True, "상대의 최선 응수는 d5예요.", ["d5"], []),
    ("ko", True, "상대가 노리는 수는 d5예요.", ["d5"], []),
    ("en", True, "Your opponent's best reply is d5.", ["d5"], []),
    ("en", True, "Your opponent threatens d5.", ["d5"], []),
    # When the viewer is not the mover, "opponent" is the mover — not an opponent move
    ("ko", False, "d5가 상대의 최선 응수예요.", [], []),
    ("ko", False, "상대의 위협은 d5예요.", [], []),
    ("en", False, "d5 is your opponent's best reply.", [], []),
]


def server_tokens(locale: str, mover_is_viewer: bool, text: str) -> list[str]:
    sheet = composed_sheet(PAWN_RACE, viewer="white" if mover_is_viewer else "black")
    opponent: set[str] = set()
    V._role_issues(text, sheet, set(), lexicon(locale), opponent)
    return sorted(opponent)


class OpponentRolesParityTest(unittest.TestCase):
    def test_server_side(self):
        for locale, miv, text, _client, want in ROWS:
            with self.subTest(text=text, mover_is_viewer=miv):
                self.assertEqual(server_tokens(locale, miv, text), want)

    def test_client_side_and_parity(self):
        calls = [{"id": str(i), "module": "lib/opponentRoles.ts", "fn": "opponentRoleList", "args": [text, miv]}
                 for i, (_loc, miv, text, _c, _s) in enumerate(ROWS)]
        out = run_harness(calls)
        for i, (locale, miv, text, want, _server) in enumerate(ROWS):
            with self.subTest(text=text, mover_is_viewer=miv):
                got = out[str(i)]
                self.assertEqual(got, want)
                # Tokens the verifier collects are collected by the client too (no chip even mid-stream).
                self.assertLessEqual(set(server_tokens(locale, miv, text)), set(got))


if __name__ == "__main__":
    unittest.main()
