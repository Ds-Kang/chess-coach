"""LLM first-token measurement (`llm_probe`), shared by `POST /api/dev/llm/probe` and the `llm_ttft` experiment.

Does nothing unless `confirm is True` (contract section 0: the LLM only when a person asks). `_llm_worker` is the only
place in the dev package that calls the LLM. Callers (`api/dev.py`, test patches) use `experiments.llm_probe`.
"""
from __future__ import annotations

import asyncio
import contextlib
import threading
import time
from typing import Any, Callable

from .errors import ExperimentRefused

LLM_TTFT_SECONDS = 7.49
"""First token of docs/bench/llm_smoke.json, measured on the Claude Code CLI provider (`claude_code:haiku`). Kept as a
generous estimate: the Claude API answers in 0.62 s (warm median, docs/bench/llm_compare_anthropic.json), a local
Ollama model takes seconds to tens of seconds."""
LLM_TTFT_REFERENCE = (f"docs/bench/llm_smoke.json measured: first token {LLM_TTFT_SECONDS} s on the Claude Code CLI "
                      "provider; the Claude API answers in 0.62 s (docs/bench/llm_compare_anthropic.json)")

DEFAULT_PROBE_SYSTEM = (
    "너는 체스 기본기 코치다. 주어진 사실만 쓰고, 한국어로 두 문장 안에 답한다."
)
DEFAULT_PROBE_USER = "내 수가 왜 나빴는지 한 문장으로 말해 줘. 사실: 평가가 1.2 떨어졌다."


def _llm_worker(loop: asyncio.AbstractEventLoop, queue: asyncio.Queue,
                provider: str | None, model: str | None,
                system: str, user: str,
                temperature: float | None, max_tokens: int | None,
                abort: threading.Event) -> None:
    """Run the sync stream on its own thread and send it to the queue; the only place the LLM is called.

    Stops at the next chunk once `abort` is set, and closes the provider's stream.
    """
    stream = None
    try:
        from ..llm import Message, get_llm
        llm = get_llm(provider, model)
        loop.call_soon_threadsafe(queue.put_nowait, (
            "meta", {"provider": getattr(llm, "provider", "?"),
                     "model": getattr(llm, "model", "?"), "repr": repr(llm)}))
        stream = llm.stream(system, [Message("user", user)], temperature=temperature, max_tokens=max_tokens)
        for chunk in stream:
            if abort.is_set():
                break
            loop.call_soon_threadsafe(queue.put_nowait, ("chunk", chunk))
    except Exception as exc:  # noqa: BLE001 - a provider failure is returned as the result
        loop.call_soon_threadsafe(queue.put_nowait, ("error", f"{type(exc).__name__}: {exc}"))
    finally:
        close = getattr(stream, "close", None)
        if close is not None:
            with contextlib.suppress(Exception):
                close()
        loop.call_soon_threadsafe(queue.put_nowait, ("end", None))


async def llm_probe(*, confirm: Any = False, provider: str | None = None,
                    model: str | None = None, system: str | None = None,
                    user: str | None = None, temperature: float | None = None,
                    max_tokens: int | None = None, budget_s: float = 90.0,
                    on_chunk: Callable[[str, int], None] | None = None) -> dict:
    """LLM time-to-first-token measurement. Raises `ExperimentRefused` unless `confirm is True`: contract section 0 pins
    the paths that send a request to the LLM to two, both only on an explicit human request.
    """
    if confirm is not True:
        raise ExperimentRefused(
            "LLM calls must be sent with confirm: true. "
            "(This app calls the LLM only when the user asks — no prefetch or warm-up calls.)"
        )
    system = system or DEFAULT_PROBE_SYSTEM
    user = user or DEFAULT_PROBE_USER

    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue()
    abort = threading.Event()
    started = time.perf_counter()
    worker = asyncio.create_task(asyncio.to_thread(
        _llm_worker, loop, queue, provider, model, system, user, temperature, max_tokens, abort))

    ttft_ms: float | None = None
    chunks = 0
    parts: list[str] = []
    meta: dict = {}
    error: str | None = None
    budget_hit = False
    deadline = time.monotonic() + max(1.0, float(budget_s))

    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                budget_hit = True
                break
            try:
                kind, payload = await asyncio.wait_for(queue.get(), timeout=min(remaining, 0.5))
            except asyncio.TimeoutError:
                continue
            if kind == "meta":
                meta = payload
            elif kind == "chunk":
                chunks += 1
                if ttft_ms is None:
                    ttft_ms = (time.perf_counter() - started) * 1000
                parts.append(payload)
                if on_chunk is not None:
                    on_chunk(payload, chunks)
            elif kind == "error":
                error = payload
            elif kind == "end":
                break
    finally:
        # On budget overrun or cancel the worker stops at the next chunk; after a normal end the call is done.
        abort.set()

    total_ms = (time.perf_counter() - started) * 1000
    if not budget_hit:
        try:
            await asyncio.wait_for(worker, timeout=5.0)
        except Exception:  # noqa: BLE001
            pass
    text = "".join(parts)
    return {
        "ttft_ms": round(ttft_ms, 1) if ttft_ms is not None else None,
        "total_ms": round(total_ms, 1),
        "chunks": chunks,
        "text": text,
        "chars": len(text),
        "provider": meta.get("provider"),
        "model": meta.get("model"),
        "repr": meta.get("repr"),
        "error": error,
        "budget_hit": budget_hit,
        "partial_streaming": chunks > 1,
        "calls": 1,
        "reference": LLM_TTFT_REFERENCE,
        "note": "This measurement calls exactly once after user confirmation. No warm-up or retries.",
    }


__all__ = ["LLM_TTFT_SECONDS", "LLM_TTFT_REFERENCE", "DEFAULT_PROBE_SYSTEM", "DEFAULT_PROBE_USER", "llm_probe"]
