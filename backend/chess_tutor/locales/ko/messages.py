"""Korean texts for API errors, import phases and chat notices.

Code emits only keys and parameters (`chess_tutor.locales.message_keys.MESSAGE_KEYS`). This module holds one Korean
sentence per key. Most are `str.format` templates (the template also sets the number format: `{count:,}`,
`{seconds:.0f}`); only sentences whose particle or move notation depends on the parameters are functions. The
registry's `chess_tutor.locales.message()` calls `render()`.

The texts are pinned byte for byte by `tests/fixtures/message_golden.json`. New texts use the polite (haeyo) style.
"""
from __future__ import annotations

from typing import Any, Callable

from ..pack_common import render_message
from . import lexicon as _lexicon
from .josa import josa


def _pgn_bad_move(p: dict) -> str:
    """Says where parsing stopped, as `12... Qh6`."""
    mark = f"{p['move_number']}." if p["color"] == "white" else f"{p['move_number']}..."
    return (f"기보의 {mark} {p['san']}에서 막혔어요. 그 자리에서 둘 수 없거나 읽을 수 없는 수예요. "
            "그 수를 고친 뒤 다시 붙여 넣어 주세요.")


def _illegal_move_note(p: dict) -> str:
    """Starts with a space because it is appended to the chat status text."""
    return f" {josa(p['move'], '은', '는')} 지금 자리에서 둘 수 없는 수라 그 가정은 재지 않았어요."


MESSAGES: dict[str, str | Callable[[dict], str]] = {
    # ── API errors ─────────────────────────────────────────────────────────────────────
    "error.not_ready": "서버가 아직 준비되지 않았어요.",
    "error.engine_unavailable": "엔진이 아직 준비되지 않았어요. 잠시 뒤 다시 시도해 주세요.",
    "error.jobs_unavailable": "잡 러너가 준비되지 않았어요.",
    "error.imports_unavailable": "가져오기 준비가 아직 안 됐어요.",
    "error.shutting_down": "서버가 종료 중이에요.",
    "error.bad_request": "요청 값이 올바르지 않아요.",
    "error.not_found.http": "요청한 것을 찾지 못했어요.",
    "error.not_found.route": "그 API 경로는 없어요.",
    "error.http": "요청을 처리하지 못했어요.",
    "error.internal": "서버 안에서 문제가 생겼어요.",
    "error.bad_host": "이 서버는 이 컴퓨터(127.0.0.1·localhost)로 들어온 요청만 받아요.",
    "error.cross_site": "다른 사이트에서 보낸 요청은 받지 않아요.",
    "error.bad_budget": "알 수 없는 분석 예산이에요: {name}",
    "error.bad_fen": "포지션(FEN)을 읽지 못했어요.",
    "error.bad_color": "색은 white 또는 black 이어야 해요.",
    "error.bad_ply": "수 번호가 범위를 벗어났어요(0~{total}).",
    "error.bad_line.mainline_unreadable": "본선에 이상한 수가 들어 있어요: {uci}",
    "error.bad_line.mainline_illegal": "본선의 수 {uci}: 그 자리에서 둘 수 없는 수예요.",
    "error.bad_line.line_unreadable": "변화 수순에 이상한 수가 들어 있어요: {uci}",
    "error.bad_line.line_illegal": "변화 수순의 수 {uci}: 그 자리에서 둘 수 없는 수예요.",
    "error.bad_line.last_unreadable": "변화 수순에 이상한 수가 있어요: {uci}",
    "error.bad_line.last_illegal": "변화 수순의 마지막 수 {uci}: 둘 수 없는 수예요.",
    "error.not_found.game": "그 게임을 찾지 못했어요.",
    "error.not_found.job": "그 잡을 찾지 못했어요.",
    "error.not_found.import": "그 가져오기를 찾지 못했어요. 서버를 다시 켰다면 다시 불러오기를 눌러 주세요.",
    "error.not_found.session": "그 대화를 찾지 못했어요.",
    "error.not_analyzable": "표준 체스가 아닌 게임(체스960 등)이라 분석할 수 없어요. 기보만 볼 수 있어요.",
    "error.client_gone": "요청이 끊겨서 사실 시트를 끝까지 만들지 않았어요.",
    "error.analysis_failed": "분석에 실패했어요.",
    "error.stream_failed": "스트림이 끊겼어요. 다시 시도해 주세요.",
    "error.stream_gap": "놓친 진행 정보가 있어 현재 상태부터 다시 보내요.",
    "error.llm_failed": "코치 답을 받지 못했어요. 위의 요약을 봐 주세요.",
    "error.empty_message": "보낼 내용을 적어 주세요.",
    "error.pgn_too_large": "PGN이 너무 길어요(최대 {max_kb:,}KB). 한 판만 붙여 넣어 주세요.",
    "error.pgn_invalid.empty": "PGN을 읽지 못했어요. 기보 전체를 붙여 넣어 주세요.",
    "error.pgn_invalid.unfinished": "진행 중인 대국은 가져올 수 없어요. 끝난 게임만 넣어 주세요.",
    "error.pgn_invalid.no_moves": "수가 들어 있지 않은 PGN이에요. 기보 본문까지 함께 붙여 넣어 주세요.",
    "error.pgn_invalid.bad_move": _pgn_bad_move,
    "error.pgn_invalid.not_pgn": "붙여 넣은 글이 PGN 기보가 아니에요. 게임 사이트에서 PGN을 복사해 붙여 넣어 주세요.",
    "error.pgn_invalid.bad_fen": ("기보의 시작 포지션(FEN 태그)이 올바르지 않아요. "
                                  "게임 사이트에서 PGN을 다시 복사해 붙여 넣어 주세요."),
    "error.pgn_invalid.variant": "{variant} 변형 체스 기보는 가져올 수 없어요. 이 앱이 다루지 못하는 변형이에요.",
    "error.bad_platform": "플랫폼은 lichess 또는 chesscom 이어야 해요.",
    "error.bad_provider": "모르는 AI 제공자예요: {provider}",
    "error.bad_engine_path.relative": "엔진 파일의 전체 경로를 넣어 주세요(예: 드라이브 문자부터 시작하는 경로).",
    "error.bad_engine_path.missing": "그 경로에 파일이 없어요. 경로를 다시 확인해 주세요.",
    "error.bad_username.lichess": "Lichess 아이디는 영문·숫자·밑줄(_)·하이픈(-)으로 된 2~30자예요.",
    "error.bad_username.chesscom": "Chess.com 아이디는 영문·숫자·밑줄(_)·하이픈(-)으로 된 3~25자예요.",
    "error.user_not_found": "그 아이디의 공개 게임을 찾지 못했어요.",
    "error.rate_limited": "{site} 서버가 요청이 너무 잦다며 잠시 막았어요. 몇 분 뒤 다시 시도해 주세요.",
    "error.network": "{site} 서버에 연결하지 못했어요. 인터넷 연결을 확인한 뒤 다시 시도해 주세요.",
    "error.upstream": "{site} 서버가 제대로 응답하지 않았어요. 잠시 뒤 다시 시도해 주세요.",
    "error.internal.import": "가져오는 중에 문제가 생겼어요. 잠시 뒤 다시 시도해 주세요.",
    "error.bad_time_class": "시간 구분은 bullet, blitz, rapid 중 하나여야 해요.",
    "error.bad_kind": "예시 종류를 알 수 없어요.",
    "error.bad_scope": "범위는 latest 또는 all이어야 해요.",
    "error.bad_games": "판 수는 50, 100, 200 중 하나여야 해요.",
    "error.deep_busy": "다른 시간 구분의 정밀 분석이 이미 돌고 있어요. 끝나거나 멈춘 뒤에 시작해 주세요.",
    "error.text": "{text}",
    # ── error detail ──────────────────────────────────────────────────────────────────
    "detail.empty_fen": "빈 FEN",
    "detail.invalid_position": "체스 규칙상 말이 되지 않는 포지션",
    "detail.no_engine_pool": "엔진 풀이 없다",
    "detail.no_prewarm_runner": "미리 데우기 러너가 없다",
    "detail.no_deep_runner": "정밀 분석 러너가 없다",
    "detail.body_field": "(본문)",
    # ── import phases ─────────────────────────────────────────────────────────────────
    "import.phase.waiting": "같은 사이트의 앞선 가져오기가 끝나길 기다리는 중",
    "import.phase.archives": "월별 목록 확인 중",
    "import.phase.stream": "게임 받는 중 {count:,}판",
    "import.phase.month": "{month} ({index}/{total})",
    "import.phase.wait": "요청이 많다고 해서 {seconds:.0f}초 기다렸다가 다시 요청하는 중",
    "import.phase.finish": "내 게임 표시 정리 중",
    "import.final.done": "다 불러왔어요",
    "import.final.cancelled": "취소했어요",
    "import.final.failed": "가져오지 못했어요",
    # ── chat ─────────────────────────────────────────────────────────────────────────
    "chat.status.writing": "코치가 답을 쓰는 중이에요.",
    "chat.note.illegal_move": _illegal_move_note,
    # Partial verification for a locale without a lexicon. This pack has a lexicon, so these are only a fallback: the
    # same text as the lexicon's issue wording.
    "chat.verify.illegal_move": lambda p: _lexicon.illegal_move(p["token"]),
    "chat.verify.unsupported_move": lambda p: _lexicon.unsupported_move(p["token"]),
    # ── jobs ───────────────────────────────────────────────────────────────────────────
    "job.error.restarted": "서버가 재시작되어 중단됐어요.",
    # ── LLM provider diagnostics (the outside text `detail`/`error` is passed through as is) ───────────────────────
    "llm.failed": "LLM 호출에 실패했어요: {error}",
    "llm.unknown_provider": "알 수 없는 LLM_PROVIDER: {provider}",
    "llm.provider_removed": "Claude Code 옵션은 없어졌어요. 설정에서 Claude (API 키)를 고르고 Anthropic API 키를 넣어 주세요.",
    "llm.compat_base_url": "openai_compat는 OPENAI_COMPAT_BASE_URL이 필요해요.",
    "llm.needs_model": "{provider}는 LLM_MODEL을 지정해야 해요(제공자 문서의 모델 이름).",
    "llm.needs_key": "{provider}는 {var}가 필요해요.",
    "llm.test.ok": "연결됐어요.",
    "llm.test.no_key": "먼저 API 키를 넣어 주세요.",
    "llm.test.auth": "키가 거부됐어요. 키가 맞는지, 아직 유효한지 확인해 주세요.",
    "llm.test.unreachable": "제공자에 연결하지 못했어요({detail}). 인터넷 연결을 확인해 주세요.",
    "llm.test.status": "제공자가 오류로 답했어요({status}).",
    "engine.test.ok": "UCI 엔진으로 응답했어요: {name}",
    "engine.test.ok_unnamed": "UCI 엔진으로 응답했어요.",
    "engine.test.spawn": "이 파일을 실행하지 못했어요({detail}). 실행 파일이 맞는지 확인해 주세요.",
    "engine.test.timeout": "{seconds}초 안에 UCI 응답이 없었어요. UCI 엔진이 맞는지 확인해 주세요.",
    "engine.test.not_uci": "UCI 엔진으로 응답하지 않았어요. UCI 엔진이 맞는지 확인해 주세요.",
    "llm.anthropic.missing_package": "anthropic 패키지가 없어요: `pip install anthropic==2.12.0`",
    "llm.anthropic.auth": "Claude API 인증 실패: ANTHROPIC_API_KEY를 확인해 주세요.",
    "llm.anthropic.model_not_found": "Claude 모델을 찾을 수 없어요: {model}",
    "llm.anthropic.rate_limited": "Claude API 요청 한도 초과. 잠시 후 다시 시도해 주세요.",
    "llm.anthropic.status": "Claude API 오류 {status}: {detail}",
    "llm.anthropic.connect": "Claude API에 연결할 수 없어요. 네트워크를 확인해 주세요.",
    "llm.anthropic.refusal": "Claude가 이 요청에 답하지 않았어요(refusal).",
    "llm.anthropic.error": "Claude API 호출에 실패했어요: {error}",
    "llm.ollama.status": "Ollama {status}: {detail} (모델을 받았나요? `ollama pull {model}`)",
    "llm.ollama.unreadable": "Ollama 응답을 읽지 못했어요: {detail}",
    "llm.ollama.error": "Ollama: {detail}",
    "llm.ollama.connect": "Ollama 서버({url})에 연결할 수 없어요. Ollama가 실행 중인가요?",
    "llm.ollama.timeout": "Ollama 응답이 너무 늦어 중단했어요({error}).",
    "llm.ollama.transport": "Ollama 통신 오류: {error}",
    "llm.compat.status": "{provider} {status}: {detail}",
    "llm.compat.unreadable": "{provider} 응답을 읽지 못했어요: {detail}",
    "llm.compat.error": "{provider} 오류: {detail}",
    "llm.compat.connect": "{provider}({url})에 연결할 수 없어요.",
    "llm.compat.timeout": "{provider} 응답이 너무 늦어 중단했어요({error}).",
    "llm.compat.transport": "{provider} 통신 오류: {error}",
}
"""Key → template (`str.format`) or function (params dict → sentence)."""


def render(key: str, params: dict[str, Any]) -> str | None:
    """None for a key this pack lacks."""
    return render_message(MESSAGES, key, params)


__all__ = ["MESSAGES", "render"]
