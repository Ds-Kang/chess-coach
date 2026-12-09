"""Smoke test of the LLM provider layer: one get_llm() call, short answer, measures first-token latency and chunks.
Several chunks mean partial streaming arrived; exactly 1 means the provider sent the whole answer at once.
The provider, model and key come from the Settings page, else `.env` (read only); a setup error is recorded too.
Usage: python scripts/bench/llm_smoke.py [--provider anthropic --model claude-haiku-5-5]
Output: private/bench/llm_smoke.json; pass --out docs/bench/llm_smoke.json to update the published one.
"""
from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

from _benchkit import backend_on_path, utf8_stdout

backend_on_path()

SYSTEM = "너는 체스 기본기 코치다. 엔진이 검증한 사실만 쓰고, 한국어로 한 문장으로만 답한다."
USER = "중앙 폰 두 개를 나란히 세우는 게 왜 좋은지 한 문장으로 말해줘."


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    from chess_tutor.config import private_root

    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider", default=None, help="default: the Settings page, else LLM_PROVIDER in .env")
    ap.add_argument("--model", default=None, help="default: the Settings page, else LLM_MODEL in .env")
    ap.add_argument("--out", type=Path, default=private_root() / "bench" / "llm_smoke.json")
    return ap.parse_args(argv)


def main(argv: list[str] | None = None) -> dict:
    utf8_stdout()
    args = parse_args(argv)
    from chess_tutor.llm import Message, get_llm

    chunks: list[tuple[float, str]] = []
    thinking_chars = 0
    record: dict = {"provider": f"{args.provider or '(settings)'}:{args.model or '(default)'}",
                    "system": SYSTEM, "user": USER}
    llm = None
    t0 = time.perf_counter()
    try:
        llm = get_llm(args.provider, args.model)
        record["provider"] = repr(llm)
        print(f"provider: {llm!r}", flush=True)
        if llm.provider == "anthropic":
            llm.client = llm.client.with_options(max_retries=0)  # a silent retry would count as answer time
        t0 = time.perf_counter()
        for chunk in llm.stream_events(SYSTEM, [Message("user", USER)]):
            if chunk.kind == "thinking":
                thinking_chars += len(chunk.text)
                continue
            chunks.append((time.perf_counter() - t0, chunk.text))
            if len(chunks) == 1:
                print(f"first token {chunks[0][0]:.2f} s", flush=True)
        record["status"] = "ok"
    except Exception as exc:  # noqa: BLE001 - record any failure as is
        record["status"] = "error"
        record["error"] = f"{type(exc).__name__}: {exc}"

    total = time.perf_counter() - t0
    text = "".join(piece for _, piece in chunks)
    record |= {
        "ttft_seconds": round(chunks[0][0], 3) if chunks else None,
        "total_seconds": round(total, 3),
        "chunks": len(chunks),
        "partial_streaming": len(chunks) > 1,  # one chunk = the whole answer at once
        "thinking_chars": thinking_chars,
        "usage": getattr(llm, "usage", None),
        "chars": len(text),
        "answer": text,
    }

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(record, ensure_ascii=False, indent=1), encoding="utf-8")

    print(f"\nstatus {record['status']} · first token {record['ttft_seconds']} s · total {record['total_seconds']} s "
          f"· {record['chunks']} chunks · {record['chars']} chars · usage {record['usage']}", flush=True)
    print(f"answer: {text.strip() or record.get('error')}", flush=True)
    print(f"\nSaved: {args.out}", flush=True)
    return record


if __name__ == "__main__":
    main()
