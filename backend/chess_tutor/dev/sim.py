"""Injector for UX experiments: `latency_ms` (delays `/api` headers), `error_rate` (random 5xx without calling the app;
both in `perf.PerfMiddleware`) and `fake_llm` (replays a recording, zero LLM calls). The knobs never lock themselves
out: `POST /api/dev/sim` gets no latency or errors, and error injection exempts all of `/api/dev/*`. Recordings:
`docs/bench/llm_smoke.json` (default) and `data/dev/llm_recordings/*.json` (`{"text": ...}` or `{"chunks": [...]}`)."""
from __future__ import annotations

import asyncio
import json
import random
import threading
import time
from pathlib import Path
from typing import AsyncIterator

from ..shared_data import ux_budget_ms

REPO = Path(__file__).resolve().parents[3]
RECORDINGS_DIR = REPO / "data" / "dev" / "llm_recordings"
LLM_SMOKE = REPO / "docs" / "bench" / "llm_smoke.json"

# Never delayed or failed, so the knobs can always be turned back.
SIM_CONTROL_PREFIX = "/api/dev/sim"
# Exempt from error injection so observation keeps working.
ERROR_EXEMPT_PREFIX = "/api/dev"

# `llm_ttft_ms` from `shared/ux_budget.json` (measured first token 7.49 s); 7500 when the file is missing (exe).
DEFAULT_TTFT_MS = ux_budget_ms("llm_ttft_ms", 7500)
DEFAULT_GAP_MS = 35

_DEFAULT_FAKE_LLM = {
    "enabled": False,
    "recording": "llm_smoke",
    "ttft_ms": DEFAULT_TTFT_MS,
    "gap_ms": DEFAULT_GAP_MS,
    "chunk_chars": 0,      # 0 = keep the recorded chunk boundaries
    "fail_after": 0,       # simulate a cut after N chunks (0 = never cut)
}

_DEFAULTS = {
    "latency_ms": 0,
    "error_rate": 0.0,
    "error_status": 503,
    "error_code": "dev_sim_error",
    "seed": None,
    "fake_llm": dict(_DEFAULT_FAKE_LLM),
}

_lock = threading.Lock()
_state: dict = {**_DEFAULTS, "fake_llm": dict(_DEFAULT_FAKE_LLM)}
_rng = random.Random()
_updated_at: float = 0.0

# Built-in recording, so the fake LLM works without recording files.
_BUILTIN_TEXT = (
    "이 수는 킹 앞의 폰을 미리 밀어서 방어 구조를 약하게 만들었습니다. "
    "엔진이 고른 수는 기물을 한 칸 더 활동적인 자리로 옮겨 중앙을 먼저 잡는 쪽이었고, "
    "그쪽이 평가로 폰 반 개쯤 더 좋습니다. 원칙으로 말하면 '공격이 시작되기 전에는 "
    "킹 앞 폰을 움직이지 않는다'에 해당합니다. 다음에는 같은 자리에서 "
    "상대가 어느 줄로 들어오려 하는지를 먼저 보세요."
)


def _clamp(value, low, high):
    return max(low, min(high, value))


def state() -> dict:
    """Copy of the current state, JSON-ready."""
    with _lock:
        snapshot = dict(_state)
        snapshot["fake_llm"] = dict(_state["fake_llm"])
        snapshot["active"] = _active_locked()
        snapshot["updated_at"] = _updated_at
    snapshot["recordings"] = sorted(recordings().keys())
    return snapshot


def _active_locked() -> bool:
    return bool(_state["latency_ms"] > 0
                or _state["error_rate"] > 0
                or _state["fake_llm"].get("enabled"))


def active() -> bool:
    """True if any knob is on. While on, every response carries `X-Dev-Sim: 1`."""
    with _lock:
        return _active_locked()


def update(**patch) -> dict:
    """Partial update; `fake_llm` takes a bool or a dict that overwrites only the given keys."""
    global _updated_at
    with _lock:
        if "latency_ms" in patch and patch["latency_ms"] is not None:
            _state["latency_ms"] = int(_clamp(int(patch["latency_ms"]), 0, 60_000))
        if "error_rate" in patch and patch["error_rate"] is not None:
            _state["error_rate"] = float(_clamp(float(patch["error_rate"]), 0.0, 1.0))
        if "error_status" in patch and patch["error_status"] is not None:
            _state["error_status"] = int(_clamp(int(patch["error_status"]), 500, 599))
        if "error_code" in patch and patch["error_code"]:
            _state["error_code"] = str(patch["error_code"])[:64]
        if "seed" in patch:
            _state["seed"] = patch["seed"]
            _rng.seed(patch["seed"])  # None falls back to system entropy
        if "fake_llm" in patch and patch["fake_llm"] is not None:
            raw = patch["fake_llm"]
            fake = _state["fake_llm"]
            if isinstance(raw, bool):
                fake["enabled"] = raw
            elif isinstance(raw, dict):
                if "enabled" in raw:
                    fake["enabled"] = bool(raw["enabled"])
                if raw.get("recording"):
                    fake["recording"] = str(raw["recording"])[:64]
                if raw.get("ttft_ms") is not None:
                    fake["ttft_ms"] = int(_clamp(int(raw["ttft_ms"]), 0, 120_000))
                if raw.get("gap_ms") is not None:
                    fake["gap_ms"] = int(_clamp(int(raw["gap_ms"]), 0, 5_000))
                if raw.get("chunk_chars") is not None:
                    fake["chunk_chars"] = int(_clamp(int(raw["chunk_chars"]), 0, 500))
                if raw.get("fail_after") is not None:
                    fake["fail_after"] = int(_clamp(int(raw["fail_after"]), 0, 10_000))
        _updated_at = time.time()
    return state()


def clear() -> dict:
    """Turns everything off and clears the stored last prompt."""
    global _updated_at, _last_prompt
    with _lock:
        _state.update({k: v for k, v in _DEFAULTS.items() if k != "fake_llm"})
        _state["fake_llm"] = dict(_DEFAULT_FAKE_LLM)
        _last_prompt = None
        _updated_at = time.time()
    return state()


_last_prompt: dict | None = None


def record_prompt(locale: str, system: str, messages: list[dict]) -> None:
    """Stores, byte for byte, the prompt a real provider would have got for a question the fake LLM answered (the
    last one only); only `api/chat._capture_prompt` calls it."""
    global _last_prompt
    with _lock:
        _last_prompt = {"locale": locale, "system": system, "messages": [dict(m) for m in messages],
                        "at": time.time()}


def last_prompt() -> dict | None:
    """Copy of the last stored prompt, or None."""
    with _lock:
        if _last_prompt is None:
            return None
        return {**_last_prompt, "messages": [dict(m) for m in _last_prompt["messages"]]}


def latency_seconds(path: str | None = None) -> float:
    """Delay in seconds to add on this path (0 = none)."""
    if path is not None and path.startswith(SIM_CONTROL_PREFIX):
        return 0.0
    with _lock:
        ms = _state["latency_ms"]
    return ms / 1000.0 if ms > 0 else 0.0


def pick_error(path: str | None = None) -> dict | None:
    """Rolls the dice on a 5xx; returns the response material if it hits, else None."""
    if path is not None and path.startswith(ERROR_EXEMPT_PREFIX):
        return None
    with _lock:
        rate = _state["error_rate"]
        status = _state["error_status"]
        code = _state["error_code"]
        if rate <= 0 or _rng.random() >= rate:
            return None
    return {
        "status": status,
        "code": code,
        "message": "개발 시뮬레이터가 주입한 오류입니다. /api/dev/sim에서 error_rate를 0으로 되돌리세요.",
        "detail": {"error_rate": rate},
    }


def _split(text: str, chunk_chars: int) -> list[str]:
    if chunk_chars <= 0:
        chunk_chars = 12
    return [text[i:i + chunk_chars] for i in range(0, len(text), chunk_chars)] or [""]


def _load_file_recordings() -> dict[str, dict]:
    out: dict[str, dict] = {}
    if not RECORDINGS_DIR.is_dir():
        return out
    for path in sorted(RECORDINGS_DIR.glob("*.json")):
        try:
            with path.open(encoding="utf-8") as fh:
                raw = json.load(fh)
        except Exception:  # noqa: BLE001 - one broken recording does not drop the rest
            continue
        chunks: list[str]
        if isinstance(raw, dict) and isinstance(raw.get("chunks"), list):
            chunks = [str(c) for c in raw["chunks"]]
        elif isinstance(raw, dict) and isinstance(raw.get("text"), str):
            chunks = _split(raw["text"], int(raw.get("chunk_chars") or 0))
        elif isinstance(raw, list):
            chunks = [str(c) for c in raw]
        else:
            continue
        out[path.stem] = {"chunks": chunks, "source": str(path.relative_to(REPO))}
    return out


def _load_llm_smoke() -> dict | None:
    """The answer of the measured run in docs/bench/llm_smoke.json, as a recording."""
    if not LLM_SMOKE.exists():
        return None
    try:
        with LLM_SMOKE.open(encoding="utf-8") as fh:
            raw = json.load(fh)
    except Exception:  # noqa: BLE001
        return None
    text = raw.get("answer") or ""
    if not isinstance(text, str) or not text:
        return None
    n = int(raw.get("chunks") or 0)
    size = max(1, len(text) // n) if n > 1 else 12
    return {
        "chunks": _split(text, size),
        "source": "docs/bench/llm_smoke.json",
        "measured": {
            "ttft_seconds": raw.get("ttft_seconds"),
            "total_seconds": raw.get("total_seconds"),
            "chunks": raw.get("chunks"),
            "provider": raw.get("provider"),
        },
    }


_recordings_cache: dict[str, dict] | None = None


def recordings() -> dict[str, dict]:
    """Name -> {chunks, source}. `builtin` is always there."""
    global _recordings_cache
    if _recordings_cache is not None:
        return _recordings_cache
    found: dict[str, dict] = {
        "builtin": {"chunks": _split(_BUILTIN_TEXT, 14), "source": "dev/sim.py"},
    }
    smoke = _load_llm_smoke()
    if smoke is not None:
        found["llm_smoke"] = smoke
    found.update(_load_file_recordings())
    _recordings_cache = found
    return found


def fake_llm_enabled() -> bool:
    with _lock:
        return bool(_state["fake_llm"].get("enabled"))


def fake_llm_config() -> dict:
    with _lock:
        return dict(_state["fake_llm"])


def fake_llm_chunks() -> list[str]:
    cfg = fake_llm_config()
    name = cfg.get("recording") or "builtin"
    table = recordings()
    rec = table.get(name) or table.get("llm_smoke") or table["builtin"]
    chunks = list(rec["chunks"])
    size = int(cfg.get("chunk_chars") or 0)
    if size > 0:
        chunks = _split("".join(chunks), size)
    return chunks


class FakeLLMBroken(RuntimeError):
    """Artificial cut made by `fail_after`, for testing the chat UI's resend."""


async def fake_llm_stream() -> AsyncIterator[str]:
    """Streams a recorded answer in chunks. Never calls an LLM; the chat route uses it when `fake_llm_enabled()`."""
    cfg = fake_llm_config()
    first_delay = int(cfg.get("ttft_ms", DEFAULT_TTFT_MS)) / 1000.0
    gap = int(cfg.get("gap_ms", DEFAULT_GAP_MS)) / 1000.0
    stop_at = int(cfg.get("fail_after") or 0)
    chunks = fake_llm_chunks()

    if first_delay > 0:
        await asyncio.sleep(first_delay)
    for index, chunk in enumerate(chunks, start=1):
        yield chunk
        if stop_at and index >= stop_at:
            raise FakeLLMBroken(
                f"개발 시뮬레이터가 {index}번째 조각에서 스트림을 끊었어요(fail_after)."
            )
        if gap > 0 and index < len(chunks):
            await asyncio.sleep(gap)


def fake_llm_estimate() -> dict:
    """Playback time, included in the /api/dev/sim response."""
    cfg = fake_llm_config()
    chunks = fake_llm_chunks()
    total_ms = int(cfg.get("ttft_ms", 0)) + max(0, len(chunks) - 1) * int(cfg.get("gap_ms", 0))
    return {
        "recording": cfg.get("recording"),
        "chunks": len(chunks),
        "chars": sum(len(c) for c in chunks),
        "ttft_ms": cfg.get("ttft_ms"),
        "gap_ms": cfg.get("gap_ms"),
        "total_ms": total_ms,
        "note": "Does not call the LLM. Replays a recording.",
    }


__all__ = [
    "state", "active", "update", "clear",
    "latency_seconds", "pick_error",
    "fake_llm_enabled", "fake_llm_config", "fake_llm_chunks", "fake_llm_stream",
    "fake_llm_estimate", "FakeLLMBroken",
    "recordings",
    "SIM_CONTROL_PREFIX", "ERROR_EXEMPT_PREFIX",
    "DEFAULT_TTFT_MS", "DEFAULT_GAP_MS",
]
