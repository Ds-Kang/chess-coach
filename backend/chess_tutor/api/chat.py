"""Coach chat (`docs/WEBAPP_CONTRACT.md` sections 2 and 3). The only app path that sends a request to the LLM (the
dev `llm/probe` aside), and only inside the request where the user sent a message (never with the dev simulator's fake
LLM on).
Event order: open, factsheet, template, status, thinking/delta xN, error (on failure), verification, done. `template`
(deterministic) goes first because the first LLM token can take seconds. No reconnect: after a disconnect the partial
text stays."""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import uuid
from typing import Any, AsyncIterator

import chess
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from .. import db
from ..analysis.engine_loop import Engines
from ..llm import LLMError, Message, get_llm
from ..llm.async_stream import astream_events
from ..llm.base import Chunk, message_dicts
from ..llm.coach_prompt import build_messages, system_prompt
from ..llm.verify import BARE_SQUARE_RE, extract_san, verify
from ..locales import active_locale, get_pack, lexicon, message
from ..settings import Settings
from ..shared_data import ux_budget_ms
from .analysis import build_node_factsheet
from .deps import (
    GameNode,
    budget_for,
    db_run,
    get_engines,
    get_settings_dep,
    resolve_node,
    resolve_node_sync,
)
from .errors import bad_request, error_body, not_found
from .sse import sse_response

log = logging.getLogger(__name__)

router = APIRouter(tags=["chat"])

HISTORY_TURNS = 4

MAX_QUESTION = 2000
TEMPERATURE = 0.3
MAX_TOKENS = 700

THINKING_TICK_S = 0.25
"""At most 4 progress events a second; more often the numbers flicker."""

UCI_RE = re.compile(r"(?<![0-9A-Za-z])([a-h][1-8][a-h][1-8][qrbnQRBN]?)(?![0-9A-Za-z])")


def render_template_event(sheet: dict, question: str | None = None, locale: str | None = None) -> dict:
    """Body of the `template` event, built by the pack of `locale`; module-level because tests swap it (`test_api_chat`)."""
    return get_pack(locale).render_template_event(sheet, question)


def _expect_ms() -> int:
    """Expected time to the first token: `llm_ttft_ms` in `shared/ux_budget.json` (7500 without the file)."""
    return ux_budget_ms("llm_ttft_ms", 7500)


class SessionBody(BaseModel):
    game_id: str
    ply: int = Field(0, ge=0)
    line: str = ""


def _create_session_sync(game_id: str, ply: int, line: str) -> dict:
    resolve_node_sync(game_id, ply, line)          # fails first if the node does not exist
    session_id = f"chat_{uuid.uuid4().hex[:12]}"
    with db.write() as conn:
        conn.execute(
            "INSERT INTO sessions (id, game_id, ply, line_json, created_at) VALUES (?,?,?,?,?)",
            (session_id, game_id, ply, json.dumps({"line": line}, ensure_ascii=False),
             int(time.time())),
        )
    return {"session_id": session_id}


@router.post("/chat/sessions")
async def create_session(body: SessionBody) -> dict:
    """A session = (game_id, ply, line). No LLM call here."""
    return await db_run(_create_session_sync, body.game_id, body.ply, body.line)


def _load_session_sync(session_id: str) -> dict:
    row = db.query_one("SELECT * FROM sessions WHERE id=?", (session_id,))
    if row is None:
        raise not_found("error.not_found.session", detail=session_id)
    line = ""
    try:
        parsed = json.loads(row.get("line_json") or "{}")
        line = parsed.get("line", "") if isinstance(parsed, dict) else str(parsed or "")
    except (TypeError, ValueError):
        line = ""
    row["line"] = line
    return row


def _save_message(row: dict) -> None:
    with db.write() as conn:
        conn.execute(
            "INSERT OR REPLACE INTO messages (id, session_id, role, content, template, "
            "verification_json, provider, model, ttft_ms, total_ms, chunks, created_at) "
            "VALUES (:id,:session_id,:role,:content,:template,:verification_json,:provider,"
            ":model,:ttft_ms,:total_ms,:chunks,:created_at)",
            row)


def _history_sync(session_id: str, turns: int) -> list[Message]:
    """The last `turns` turns, alternating user/assistant (providers require alternation)."""
    rows = db.query(
        "SELECT role, content, template FROM messages WHERE session_id=? "
        "ORDER BY created_at DESC, rowid DESC LIMIT ?",
        (session_id, turns * 2))
    rows.reverse()
    out: list[Message] = []
    for row in rows:
        role = "assistant" if row["role"] == "assistant" else "user"
        content = (row.get("content") or row.get("template") or "").strip()
        if not content:
            continue
        if out and out[-1].role == role:
            out[-1] = Message(role, f"{out[-1].content}\n{content}")
            continue
        out.append(Message(role, content))
    while out and out[0].role != "user":
        out.pop(0)
    return out


def counterfactual_from_question(node: GameNode, text: str, locale: str | None = None) -> tuple[chess.Move | None, str]:
    """Pick one counterfactual from the question: `(move, note)`. A legal SAN/UCI candidate is measured; an illegal one
    is not (no wasted engine time) and the note says why."""
    board = node.board_before
    played = node.played_move.uci() if node.played_move else None
    wants = any(hint in text for hint in lexicon(locale).COUNTERFACTUAL_HINTS)
    illegal: list[str] = []

    for token in UCI_RE.findall(text or ""):
        try:
            move = chess.Move.from_uci(token)
        except ValueError:
            continue
        if move in board.legal_moves and move.uci() != played:
            return move, ""

    for token in extract_san(text):
        bare = bool(BARE_SQUARE_RE.match(token.rstrip("+#")))
        if bare and not wants:
            continue        # a square mention, as in "is the e4 square weak?"
        try:
            move = board.parse_san(token)
        except ValueError:
            if not bare:
                illegal.append(token)
            continue
        if played and move.uci() == played:
            continue        # the move actually played, not a counterfactual
        return move, ""

    if illegal:
        return None, message("chat.note.illegal_move", locale, move=illegal[0])
    return None, ""


class MessageBody(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_QUESTION)


def _fake_llm_on(settings: Settings) -> bool:
    """Are the dev tools on and the simulator's fake LLM enabled? Checked per request (toggled at runtime)."""
    if not settings.dev:
        return False
    try:
        from ..dev import sim
        return bool(sim.fake_llm_enabled())
    except Exception:  # noqa: BLE001 - dev module missing or broken: use the real LLM
        log.debug("Could not read the fake-LLM state", exc_info=True)
        return False


async def _fake_llm_events() -> AsyncIterator[Chunk]:
    """`dev.sim.fake_llm_stream()` shaped like `astream_events()`; `fail_after` becomes an `LLMError`, like a real
    provider drop. Zero LLM calls."""
    from ..dev import sim

    try:
        async for piece in sim.fake_llm_stream():
            yield Chunk("text", piece)
    except sim.FakeLLMBroken as exc:
        raise LLMError(str(exc)) from exc


def _prompt(history: list[Message], sheet: dict, question: str, locale: str) -> tuple[str, list[Message]]:
    """The coach prompt (system, messages); the real provider and the dev record (`_capture_prompt`) use the same bytes."""
    return system_prompt(locale), build_messages(history, sheet, question, locale)


def _capture_prompt(locale: str, system: str, messages: list[Message]) -> None:
    """Fake-LLM path only: record the prompt that would have been sent (`last_prompt` of `GET /api/dev/sim`)."""
    from ..dev import sim

    sim.record_prompt(locale, system, message_dicts(messages))


async def _chat_stream(engines: Engines, session: dict, node: GameNode,
                       question: str, history: list[Message],
                       *, fake_llm: bool = False) -> AsyncIterator[Any]:
    session_id = session["id"]
    started = time.perf_counter()
    message_id = f"msg_{uuid.uuid4().hex[:12]}"
    now = int(time.time())
    locale = active_locale()        # the coach answers in the UI language; question and answer use its lexicon

    await db_run(_save_message, {
        "id": f"msg_{uuid.uuid4().hex[:12]}", "session_id": session_id, "role": "user",
        "content": question, "template": None, "verification_json": None,
        "provider": None, "model": None, "ttft_ms": None, "total_ms": None,
        "chunks": None, "created_at": now,
    })
    yield ("open", {"message_id": message_id})

    move, note = counterfactual_from_question(node, question, locale)
    sheet = await build_node_factsheet(engines, node, budget_for("chat"),
                                       counterfactual_move=move)
    yield ("factsheet", sheet)

    template = render_template_event(sheet, question, locale)
    template_text = template.get("text", "")
    yield ("template", template)

    yield ("status", {
        "phase": "llm",
        "note": message("chat.status.writing", locale) + note,
        "expect_ms": _expect_ms(),
    })

    parts: list[str] = []
    chunks = 0
    ttft_ms: int | None = None
    provider: str | None = None
    model: str | None = None
    failed: dict | None = None
    llm_started = time.perf_counter()
    thinking_chars = 0
    thinking_deltas = 0
    last_thinking_at = 0.0

    try:
        if fake_llm:
            # Dev simulator: `get_llm()` is not called.
            provider, model = "dev_sim", "fake_llm"
            _capture_prompt(locale, *_prompt(history, sheet, question, locale))
            events = _fake_llm_events()
        else:
            llm = await asyncio.to_thread(get_llm)     # in a thread: it reads .env
            provider, model = llm.provider, llm.model
            events = astream_events(llm, *_prompt(history, sheet, question, locale),
                                    temperature=TEMPERATURE, max_tokens=MAX_TOKENS)
        # Thinking goes out only as progress, never as text: a model can think for minutes before the first text,
        # so counting it shows the app is alive.
        async for chunk in events:
            if chunk.kind == "thinking":
                thinking_chars += len(chunk.text)
                thinking_deltas += 1
                now = time.perf_counter()
                if now - last_thinking_at >= THINKING_TICK_S:
                    last_thinking_at = now
                    yield ("thinking", {"chars": thinking_chars,
                                        "deltas": thinking_deltas,
                                        "elapsed_s": round(now - llm_started, 1)})
                continue
            if ttft_ms is None:
                ttft_ms = int((time.perf_counter() - llm_started) * 1000)
            chunks += 1
            parts.append(chunk.text)
            yield ("delta", {"text": chunk.text})
    except asyncio.CancelledError:
        raise
    except LLMError as exc:
        # Message key from the provider layer (`llm.*`); external text stays in the params, rendered in this locale.
        failed = error_body("llm_failed", exc.key, params=exc.params, locale=locale)
    except Exception as exc:  # noqa: BLE001
        log.exception("LLM call failed")
        failed = error_body("llm_failed", "error.llm_failed", type(exc).__name__, locale=locale)
    if failed is not None:
        yield ("error", failed)

    answer = "".join(parts).strip()
    checked = answer or template_text

    # No regeneration: one LLM call per question.
    verification = verify(checked, sheet, board=node.board_before, locale=locale)
    yield ("verification", verification)

    total_ms = int((time.perf_counter() - started) * 1000)
    await db_run(_save_message, {
        "id": message_id, "session_id": session_id, "role": "assistant",
        "content": answer or None, "template": template_text,
        "verification_json": json.dumps(verification, ensure_ascii=False),
        "provider": provider, "model": model, "ttft_ms": ttft_ms,
        "total_ms": total_ms, "chunks": chunks, "created_at": int(time.time()),
    })
    yield ("done", {"latency": {"ttft_ms": ttft_ms or 0, "total_ms": total_ms},
                    "chunks": chunks})


@router.post("/chat/sessions/{session_id}/messages")
async def post_message(session_id: str, body: MessageBody,
                       engines: Engines = Depends(get_engines),
                       settings: Settings = Depends(get_settings_dep)):
    """**The only non-dev route that calls the LLM**, and only inside the user's request."""
    question = body.text.strip()
    if not question:
        raise bad_request("empty_message", "error.empty_message")

    session = await db_run(_load_session_sync, session_id)
    node = await resolve_node(session["game_id"], session["ply"] or 0, session["line"])
    history = await db_run(_history_sync, session_id, HISTORY_TURNS)
    return sse_response(_chat_stream(engines, session, node, question, history,
                                     fake_llm=_fake_llm_on(settings)))


__all__ = ["router", "counterfactual_from_question"]
