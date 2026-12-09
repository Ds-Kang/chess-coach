"""Short English messages: API errors, error details, import phases, chat notes, job errors and the LLM provider's
diagnostics.

The code emits keys and parameters only (`chess_tutor.locales.message_keys.MESSAGE_KEYS`). Most entries are
`str.format` templates (numbers are formatted by the template: `{count:,}`, `{seconds:.0f}`); the few whose grammar
depends on a parameter are functions. The registry's `chess_tutor.locales.message()` calls `render()`.

Style: plain, friendly sentences for a club player, no jargon. A message never blames the user.
"""
from __future__ import annotations

from typing import Any, Callable

from ..pack_common import render_message
from . import lexicon as _lexicon
from .grammar import plural


def _pgn_bad_move(p: dict) -> str:
    """Says where the paste stopped, as `12... Qh6`."""
    mark = f"{p['move_number']}." if p["color"] == "white" else f"{p['move_number']}..."
    return (f"The moves stop at {mark} {p['san']}: that move can't be played there or can't be read. "
            "Fix that move and paste the game again.")


def _illegal_move_note(p: dict) -> str:
    """Appended to the chat status text, so it starts with a space."""
    return f" {p['move']} can't be played in this position, so that idea wasn't calculated."


def _wait(p: dict) -> str:
    seconds = round(p["seconds"])
    return f"Too many requests, so waiting {seconds:.0f} {plural(seconds, 'second')} before trying again"


MESSAGES: dict[str, str | Callable[[dict], str]] = {
    # ── API errors ───────────────────────────────────────────────────────────────────
    "error.not_ready": "The server isn't ready yet.",
    "error.engine_unavailable": "The engine isn't ready yet. Please try again in a moment.",
    "error.jobs_unavailable": "The job runner isn't ready.",
    "error.imports_unavailable": "Importing isn't ready yet.",
    "error.shutting_down": "The server is shutting down.",
    "error.bad_request": "The request has an invalid value.",
    "error.not_found.http": "That wasn't found.",
    "error.not_found.route": "There is no such API path.",
    "error.http": "The request couldn't be handled.",
    "error.internal": "Something went wrong inside the server.",
    "error.bad_host": "This server only accepts requests from this computer (127.0.0.1 or localhost).",
    "error.cross_site": "Requests sent from another site are not accepted.",
    "error.bad_budget": "Unknown analysis budget: {name}",
    "error.bad_fen": "The position (FEN) couldn't be read.",
    "error.bad_color": "The color must be white or black.",
    "error.bad_ply": "The move number is out of range (0 to {total}).",
    "error.bad_line.mainline_unreadable": "The main line has a move that can't be read: {uci}",
    "error.bad_line.mainline_illegal": "Main-line move {uci}: it can't be played in that position.",
    "error.bad_line.line_unreadable": "The variation has a move that can't be read: {uci}",
    "error.bad_line.line_illegal": "Variation move {uci}: it can't be played in that position.",
    "error.bad_line.last_unreadable": "The variation has an odd move: {uci}",
    "error.bad_line.last_illegal": "Last variation move {uci}: it can't be played.",
    "error.not_found.game": "That game wasn't found.",
    "error.not_found.job": "That job wasn't found.",
    "error.not_found.import": "That import wasn't found. If you restarted the server, press import again.",
    "error.not_found.session": "That conversation wasn't found.",
    "error.not_analyzable": ("This game isn't standard chess (Chess960 or another variant), so it can't be analyzed. "
                             "You can still look through the moves."),
    "error.client_gone": "The request was cancelled, so the fact sheet wasn't finished.",
    "error.analysis_failed": "The analysis failed.",
    "error.stream_failed": "The stream was cut off. Please try again.",
    "error.stream_gap": "Some progress updates were missed, so here is the current state again.",
    "error.llm_failed": "The coach's answer didn't arrive. Please read the summary above.",
    "error.empty_message": "Please write something to send.",
    "error.pgn_too_large": "The PGN is too long (at most {max_kb:,} KB). Please paste one game only.",
    "error.pgn_invalid.empty": "The PGN couldn't be read. Please paste the whole game.",
    "error.pgn_invalid.unfinished": "Games still in progress can't be imported. Please paste finished games only.",
    "error.pgn_invalid.no_moves": "This PGN has no moves. Please paste the moves of the game as well.",
    "error.pgn_invalid.bad_move": _pgn_bad_move,
    "error.pgn_invalid.not_pgn": "The pasted text isn't a PGN game. Copy the PGN from a game site and paste it here.",
    "error.pgn_invalid.bad_fen": ("The game's starting position (FEN tag) isn't valid. "
                                  "Copy the PGN from the game site again and paste it here."),
    "error.pgn_invalid.variant": "{variant} games can't be imported. This app doesn't handle that variant.",
    "error.bad_platform": "The platform must be lichess or chesscom.",
    "error.bad_provider": "Unknown AI provider: {provider}",
    "error.bad_engine_path.relative": "Enter the full path to the engine file (starting from the drive or root).",
    "error.bad_engine_path.missing": "There is no file at that path. Check the path and try again.",
    "error.bad_username.lichess": ("A Lichess username has 2 to 30 characters: letters, digits, underscores (_) "
                                   "and hyphens (-)."),
    "error.bad_username.chesscom": ("A Chess.com username has 3 to 25 characters: letters, digits, underscores (_) "
                                    "and hyphens (-)."),
    "error.user_not_found": "No public games were found for that username.",
    "error.rate_limited": "The {site} server says there were too many requests and paused us. "
                          "Please try again in a few minutes.",
    "error.network": "Couldn't connect to the {site} server. Check your internet connection and try again.",
    "error.upstream": "The {site} server didn't answer properly. Please try again in a moment.",
    "error.internal.import": "Something went wrong while importing. Please try again in a moment.",
    "error.bad_time_class": "The time class must be bullet, blitz or rapid.",
    "error.bad_kind": "Unknown kind of example.",
    "error.bad_scope": "The scope must be latest or all.",
    "error.bad_games": "The number of games must be 50, 100 or 200.",
    "error.deep_busy": ("A deep analysis for another time class is already running. "
                        "Start this one after it finishes or is stopped."),
    "error.text": "{text}",
    # ── error details ────────────────────────────────────────────────────────────────
    "detail.empty_fen": "empty FEN",
    "detail.invalid_position": "a position that is impossible under the rules of chess",
    "detail.no_engine_pool": "no engine pool",
    "detail.no_prewarm_runner": "no prewarm runner",
    "detail.no_deep_runner": "no deep-analysis runner",
    "detail.body_field": "(body)",
    # ── import phases ────────────────────────────────────────────────────────────────
    "import.phase.waiting": "Waiting for the earlier import from the same site to finish",
    "import.phase.archives": "Checking the monthly archives",
    "import.phase.stream": "Downloading games: {count:,}",
    "import.phase.month": "{month} ({index}/{total})",
    "import.phase.wait": _wait,
    "import.phase.finish": "Marking your games",
    "import.final.done": "All imported",
    "import.final.cancelled": "Cancelled",
    "import.final.failed": "Import failed",
    # ── chat ─────────────────────────────────────────────────────────────────────────
    "chat.status.writing": "The coach is writing an answer.",
    "chat.note.illegal_move": _illegal_move_note,
    # Partial verification for a locale without a lexicon. This pack has a lexicon, so these are only a fallback: the
    # same text as the lexicon's issue wording.
    "chat.verify.illegal_move": lambda p: _lexicon.illegal_move(p["token"]),
    "chat.verify.unsupported_move": lambda p: _lexicon.unsupported_move(p["token"]),
    # ── jobs ─────────────────────────────────────────────────────────────────────────
    "job.error.restarted": "Stopped because the server restarted.",
    # ── LLM provider diagnostics. The outside text (`detail`, `error`) is passed through as is ──────────────────────
    "llm.failed": "The coach call failed: {error}",
    "llm.unknown_provider": "Unknown LLM_PROVIDER: {provider}",
    "llm.provider_removed": ("The Claude Code option was removed. Choose Claude (API key) on the Settings "
                             "page and add your Anthropic API key."),
    "llm.compat_base_url": "openai_compat needs OPENAI_COMPAT_BASE_URL.",
    "llm.needs_model": "{provider} needs LLM_MODEL (the model name from the provider's docs).",
    "llm.needs_key": "{provider} needs {var}.",
    "llm.test.ok": "Connected.",
    "llm.test.no_key": "Add an API key first.",
    "llm.test.auth": "The key was rejected. Check that it is correct and still active.",
    "llm.test.unreachable": "Couldn't reach the provider ({detail}). Check your connection.",
    "llm.test.status": "The provider answered with an error ({status}).",
    "engine.test.ok": "It answered as a UCI engine: {name}",
    "engine.test.ok_unnamed": "It answered as a UCI engine.",
    "engine.test.spawn": "Couldn't run this file ({detail}). Check that it is an executable.",
    "engine.test.timeout": "No UCI answer within {seconds} s. Check that it is a UCI engine.",
    "engine.test.not_uci": "It did not answer as a UCI engine. Check that it is a UCI engine.",
    "llm.anthropic.missing_package": "The anthropic package isn't installed: `pip install anthropic==2.12.0`",
    "llm.anthropic.auth": "Claude API authentication failed. Please check ANTHROPIC_API_KEY.",
    "llm.anthropic.model_not_found": "Claude model not found: {model}",
    "llm.anthropic.rate_limited": "Claude API rate limit reached. Please try again in a moment.",
    "llm.anthropic.status": "Claude API error {status}: {detail}",
    "llm.anthropic.connect": "Couldn't connect to the Claude API. Please check your network.",
    "llm.anthropic.refusal": "Claude didn't answer this request (refusal).",
    "llm.anthropic.error": "Claude API call failed: {error}",
    "llm.ollama.status": "Ollama {status}: {detail} (Is the model downloaded? `ollama pull {model}`)",
    "llm.ollama.unreadable": "Couldn't read the Ollama response: {detail}",
    "llm.ollama.error": "Ollama: {detail}",
    "llm.ollama.connect": "Couldn't connect to the Ollama server ({url}). Is Ollama running?",
    "llm.ollama.timeout": "Ollama answered too slowly, so the call was stopped ({error}).",
    "llm.ollama.transport": "Ollama connection error: {error}",
    "llm.compat.status": "{provider} {status}: {detail}",
    "llm.compat.unreadable": "Couldn't read the {provider} response: {detail}",
    "llm.compat.error": "{provider} error: {detail}",
    "llm.compat.connect": "Couldn't connect to {provider} ({url}).",
    "llm.compat.timeout": "{provider} answered too slowly, so the call was stopped ({error}).",
    "llm.compat.transport": "{provider} connection error: {error}",
}
"""Key -> template (`str.format`) or function (parameter dict -> sentence)."""


def render(key: str, params: dict[str, Any]) -> str | None:
    """None for a key this pack lacks."""
    return render_message(MESSAGES, key, params)


__all__ = ["MESSAGES", "render"]
