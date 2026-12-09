"""Coach answers per model on a fixed position set: speed and verifier violations, with the prompt the app sends.

Every model gets identical input: each position's fact sheet is built once with the tools/ Stockfish (`chat` budget,
on a temporary DB) and cached, then the app's system prompt and message builder turn it into the request, with the
chat panel's "why was it bad" question, the app's temperature and length cap. Per call: time to first answer text,
total time, input/output tokens and tokens/s when the provider reports them, USD per answer for priced Claude API
models, `verify()` violations, whether the answer hit the length cap, cold (first call of a configuration, after an
unload on Ollama) or warm, and peak GPU memory sampled with `nvidia-smi`.

Usage (from the repo root; each call is a real LLM request):
    python scripts/bench/llm_compare.py --provider ollama --models gemma4:e4b-it-qat,ministral-3:8b --think on,off
    python scripts/bench/llm_compare.py --provider anthropic --models claude-haiku-5-5 --think off --rounds 1
    python scripts/bench/llm_compare.py --from-raw private/bench/llm_compare.json --summary docs/bench/<name>.json
`--think` (Ollama and Anthropic) and `--num-ctx` (Ollama) take comma lists; each combination is one configuration.
The engine cache goes to a temporary DB, so the Settings page's provider choice is not read; the API key saved there
(else the `.env` variable) is read once before the switch, read only. Claude API calls run without SDK retries, so a
failure is recorded instead of being hidden in the timing.
Input: private/eval/testset_candidates.json; fact sheets cached in private/bench/llm_compare_sheets.<locale>.json.
Output: --out raw rows with FENs and answers (private/bench/), --summary FEN-free aggregates (for docs/bench/).
"""
from __future__ import annotations

import argparse
import hashlib
import itertools
import json
import logging
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable

from _benchkit import backend_on_path, utf8_stdout

REPO = Path(__file__).resolve().parents[2]
backend_on_path()

SEED = 20260922                 # same draw as `dev.experiments.load_positions`
QUESTIONS = {"en": "Why was it bad?", "ko": "왜 나빴어요?"}   # the chat panel's `questions.why` preset
THINK = {"on": True, "off": False, "unset": None}
THINK_PROVIDERS = ("ollama", "anthropic")
VRAM_TICK_S = 0.25
# Claude API list prices, USD per million input / output tokens (Haiku 5.5: prompts up to 100K tokens; the coach
# prompt is far below that). https://platform.claude.com/docs/en/about-claude/pricing
PRICES_USD_PER_MTOK = {
    "claude-haiku-5-5": (0.10, 0.50),
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-5-5": (2.00, 10.00),
}


def usd(model: str, input_tokens, output_tokens) -> float | None:
    """The list price of one call; None for unpriced models or when the provider reported no tokens."""
    price = PRICES_USD_PER_MTOK.get(model)
    if price is None or not isinstance(input_tokens, int) or not isinstance(output_tokens, int):
        return None
    return round((input_tokens * price[0] + output_tokens * price[1]) / 1e6, 6)


# --- Positions ---

def position_id(entry: dict) -> str:
    return hashlib.sha1(f"{entry['fen']}|{entry['played']}".encode()).hexdigest()[:12]


def sample_positions(entries: list[dict], n: int, seed: int = SEED) -> list[dict]:
    """A fixed-seed draw of `n` candidates with a FEN and a legal played move."""
    import chess

    pool = list(entries)
    random.Random(seed).shuffle(pool)
    out: list[dict] = []
    for entry in pool:
        if len(out) >= n:
            break
        try:
            board = chess.Board(entry["fen"])
            board.parse_san(entry["played"])
        except Exception:  # noqa: BLE001 - skip an unreadable candidate
            continue
        out.append({**entry, "id": position_id(entry)})
    return out


def _context(entry: dict, board) -> dict:
    """The fact sheet's `context` as `api.deps` builds it for a game node (no game id or URL)."""
    viewer = entry.get("my_color") or "white"
    mover = "white" if board.turn else "black"
    return {"ply": entry.get("ply"), "time_class": entry.get("time_class"),
            "clock": {"my_remaining_s": None, "spent_on_move_s": None, "time_class": entry.get("time_class")},
            "opening": {"eco": entry.get("eco"), "name": entry.get("opening")},
            "viewer_color": viewer, "mover_is_viewer": mover == viewer, "viewer_known": bool(entry.get("my_color"))}


def build_sheets(positions: list[dict], cache: Path) -> dict[str, dict]:
    """Fact sheets by position id; only missing ones are built (engine), and the cache is saved after each."""
    import chess

    sheets: dict[str, dict] = json.loads(cache.read_text(encoding="utf-8")) if cache.exists() else {}
    missing = [p for p in positions if p["id"] not in sheets]
    if not missing:
        return sheets
    from chess_tutor.analysis.engine_loop import BUDGETS, find_engine, standalone_pool
    from chess_tutor.analysis.factsheet import build_factsheet_async
    from chess_tutor.db import init_db

    print(f"building {len(missing)} fact sheet(s) with {find_engine().name}", flush=True)
    with standalone_pool("bench", 2, exe=find_engine()) as (loop, pool):
        init_db()
        for entry in missing:
            board = chess.Board(entry["fen"])
            t0 = time.perf_counter()
            sheets[entry["id"]] = loop.run(build_factsheet_async(
                pool, board, board.turn, played_move=board.parse_san(entry["played"]), budget=BUDGETS["chat"],
                context=_context(entry, board)), timeout=180)
            print(f"  {entry['id']} {time.perf_counter() - t0:.1f} s", flush=True)
            cache.parent.mkdir(parents=True, exist_ok=True)
            cache.write_text(json.dumps(sheets, ensure_ascii=False), encoding="utf-8")
    return sheets


# --- GPU memory and Ollama state ---

class VramSampler:
    """Peak `memory.used` (MiB, all GPUs summed) between `start()` and `stop()`; None without `nvidia-smi`."""

    def __init__(self) -> None:
        self.available = shutil.which("nvidia-smi") is not None
        self._peak: int | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @staticmethod
    def read() -> int | None:
        try:
            out = subprocess.run(["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                                 capture_output=True, text=True, timeout=5).stdout
            return sum(int(x) for x in out.split())
        except Exception:  # noqa: BLE001 - no GPU reading is not a bench failure
            return None

    def _run(self) -> None:
        while not self._stop.is_set():
            value = self.read()
            if value is not None:
                self._peak = max(self._peak or 0, value)
            self._stop.wait(VRAM_TICK_S)

    def start(self) -> None:
        if self.available:
            self._peak = None
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def stop(self) -> int | None:
        if self._thread is not None:
            self._stop.set()
            self._thread.join()
            self._thread = None
        return self._peak


def _ollama_post(base_url: str, path: str, body: dict | None = None) -> dict:
    import httpx

    r = httpx.request("POST" if body is not None else "GET", f"{base_url}{path}", json=body, timeout=60)
    r.raise_for_status()
    return r.json()


def ollama_unload(base_url: str) -> None:
    """Unloads every running model, so the next call is a cold load."""
    for item in _ollama_post(base_url, "/api/ps").get("models", []):
        _ollama_post(base_url, "/api/generate", {"model": item["name"], "keep_alive": 0})


def ollama_placement(base_url: str, model: str) -> dict | None:
    """Size, GPU share and context of a loaded model (`/api/ps`); GPU share under 1 means layers run on the CPU."""
    for item in _ollama_post(base_url, "/api/ps").get("models", []):
        if item.get("name") == model or item.get("model") == model:
            size, vram = item.get("size") or 0, item.get("size_vram") or 0
            return {"size_mib": round(size / 2**20), "vram_mib": round(vram / 2**20),
                    "gpu_share": round(vram / size, 3) if size else None,
                    "context_length": item.get("context_length")}
    return None


# --- One call ---

class _CutLog(logging.Handler):
    """Providers without `usage` still log a length cut ("cut at the length cap")."""

    def __init__(self) -> None:
        super().__init__(logging.WARNING)
        self.seen = False

    def emit(self, record: logging.LogRecord) -> None:
        if "length cap" in record.getMessage():
            self.seen = True


def _tokens_per_s(usage: dict | None, total_s: float, ttft_s: float | None) -> float | None:
    out = (usage or {}).get("output_tokens")
    if not isinstance(out, int) or out <= 0:
        return None
    decode = (usage or {}).get("decode_s")
    seconds = decode if isinstance(decode, (int, float)) and decode > 0 else total_s - (ttft_s or 0.0)
    return round(out / seconds, 1) if seconds > 0 else None


def score(text: str, sheet: dict, locale: str) -> dict:
    """The verifier's verdict on one answer, as the app runs it (board from the sheet's FEN)."""
    from chess_tutor.llm.verify import verify

    if not text.strip():
        return {"verify_ok": None, "violations": None, "issue_kinds": []}
    result = verify(text, sheet, locale=locale)
    issues = result.get("issues") or []
    return {"verify_ok": bool(result.get("ok")), "violations": len(issues),
            "issue_kinds": [issue.get("kind") for issue in issues], "issues": issues}


def call_once(llm, system: str, messages: list, sheet: dict, locale: str, *, temperature: float | None,
              max_tokens: int | None, vram: VramSampler | None = None) -> dict:
    """One streamed answer, timed and scored."""
    cut_log = _CutLog()
    llm_logger = logging.getLogger("chess_tutor.llm")
    level = llm_logger.level
    if llm_logger.getEffectiveLevel() > logging.WARNING:
        llm_logger.setLevel(logging.WARNING)      # a quieter `chess_tutor` logger would drop the warning
    llm_logger.addHandler(cut_log)
    parts: list[str] = []
    row: dict[str, Any] = {"ok": True, "ttft_s": None, "first_event_s": None, "chunks": 0, "thinking_chars": 0}
    if vram is not None:
        vram.start()
    t0 = time.perf_counter()
    try:
        for chunk in llm.stream_events(system, messages, temperature=temperature, max_tokens=max_tokens):
            now = round(time.perf_counter() - t0, 3)
            if row["first_event_s"] is None:
                row["first_event_s"] = now
            if chunk.kind == "thinking":
                row["thinking_chars"] += len(chunk.text)
                continue
            if row["ttft_s"] is None:
                row["ttft_s"] = now
            row["chunks"] += 1
            parts.append(chunk.text)
    except Exception as exc:  # noqa: BLE001 - record any failure as is
        row |= {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        llm_logger.removeHandler(cut_log)
        llm_logger.setLevel(level)
    total = round(time.perf_counter() - t0, 3)
    peak = vram.stop() if vram is not None else None
    usage = getattr(llm, "usage", None) if row["ok"] else None
    text = "".join(parts).strip()
    row |= {
        "total_s": total, "chars": len(text), "empty": not text,
        "input_tokens": (usage or {}).get("input_tokens"), "output_tokens": (usage or {}).get("output_tokens"),
        "thinking_tokens": (usage or {}).get("thinking_tokens"),
        "load_s": (usage or {}).get("load_s"), "prefill_s": (usage or {}).get("prefill_s"),
        "tokens_per_s": _tokens_per_s(usage, total, row["ttft_s"]),
        "cut": bool((usage or {}).get("cut")) or cut_log.seen,
        "vram_peak_mib": peak, "answer": text,
    }
    return row | score(text, sheet, locale)


# --- Runs ---

def configurations(models: list[str], thinks: list[str], num_ctxs: list[int | None]) -> list[dict]:
    return [{"model": m, "think": t, "num_ctx": c} for m, t, c in itertools.product(models, thinks, num_ctxs)]


def config_name(cfg: dict) -> str:
    parts = [cfg["model"]]
    if cfg.get("think") not in (None, "unset"):
        parts.append(f"think={cfg['think']}")
    if cfg.get("num_ctx"):
        parts.append(f"ctx={cfg['num_ctx']}")
    return " ".join(parts)


def run_config(llm, cfg: dict, positions: list[dict], sheets: dict[str, dict], *, rounds: int, locale: str,
               question: str, temperature: float | None, max_tokens: int | None, cap_s: float,
               vram: VramSampler | None = None, placement: Callable[[], dict | None] | None = None,
               on_row: Callable[[dict, dict], None] | None = None) -> dict:
    """All rounds of one configuration. The first call is the cold one. Stops early when the projected time passes
    `cap_s` (projection: elapsed + mean warm call × calls left)."""
    from chess_tutor.llm.coach_prompt import build_messages, system_prompt

    system = system_prompt(locale)
    rows: list[dict] = []
    result: dict[str, Any] = {"config": cfg, "name": config_name(cfg), "rows": rows, "stopped_early": None,
                              "placement": None}
    calls = [(r, p) for r in range(1, rounds + 1) for p in positions]
    started = time.perf_counter()
    for i, (rnd, entry) in enumerate(calls):
        sheet = sheets[entry["id"]]
        messages = build_messages([], sheet, question, locale)
        row = {"config": result["name"], "round": rnd, "position": entry["id"], "seq": i + 1, "cold": i == 0,
               "prompt_chars": len(system) + sum(len(m.content) for m in messages)}
        row |= call_once(llm, system, messages, sheet, locale, temperature=temperature, max_tokens=max_tokens,
                         vram=vram)
        row["usd"] = usd(cfg["model"], row["input_tokens"], row["output_tokens"])
        rows.append(row)
        if i == 0 and placement is not None:
            result["placement"] = placement()
        if on_row is not None:
            on_row(row, result)
        elapsed = time.perf_counter() - started
        warm = [r["total_s"] for r in rows if not r["cold"]] or [row["total_s"]]
        left = len(calls) - i - 1
        if left and elapsed + statistics.mean(warm) * left > cap_s:
            result["stopped_early"] = (f"projected {elapsed + statistics.mean(warm) * left:.0f} s over the "
                                       f"{cap_s:.0f} s cap after {i + 1} of {len(calls)} calls")
            break
    return result


# --- Summary ---

def _median(xs: list) -> float | None:
    xs = [x for x in xs if isinstance(x, (int, float))]
    return round(statistics.median(xs), 2) if xs else None


def _p90(xs: list) -> float | None:
    xs = sorted(x for x in xs if isinstance(x, (int, float)))
    return round(xs[min(len(xs) - 1, int(0.9 * len(xs)))], 2) if xs else None


def summarize_config(result: dict) -> dict:
    """FEN-free aggregates of one configuration (no answers, no position ids)."""
    rows = result["rows"]
    ok = [r for r in rows if r.get("ok")]
    cold = next((r for r in rows if r.get("cold")), None)
    # Warm: model loaded, prompt new. Repeat: a prompt an earlier round already sent, which a provider-side prompt
    # cache (Ollama keeps recent prompts) can answer without prefill, so it is kept apart.
    warm = [r for r in ok if not r.get("cold") and r.get("round", 1) == 1]
    repeat = [r for r in ok if r.get("round", 1) > 1]
    answered = [r for r in ok if not r.get("empty")]
    kinds: dict[str, int] = {}
    for r in answered:
        for kind in r.get("issue_kinds") or []:
            kinds[kind] = kinds.get(kind, 0) + 1
    vram = [r.get("vram_peak_mib") for r in rows if isinstance(r.get("vram_peak_mib"), int)]
    costs = [r["usd"] for r in ok if isinstance(r.get("usd"), (int, float))]

    def spread(group: list[dict], key: str) -> dict:
        return {"median": _median([r.get(key) for r in group]), "p90": _p90([r.get(key) for r in group])}

    return {
        "name": result["name"], **result["config"],
        "calls": len(rows), "errors": len(rows) - len(ok), "empty_answers": len(ok) - len(answered),
        "cold": None if cold is None else {k: cold.get(k) for k in ("ttft_s", "total_s", "load_s", "ok")},
        "warm_ttft_s": spread(warm, "ttft_s"), "warm_total_s": spread(warm, "total_s"),
        "warm_prefill_s_median": _median([r.get("prefill_s") for r in warm]),
        "repeat_ttft_s": spread(repeat, "ttft_s"), "repeat_total_s": spread(repeat, "total_s"),
        "first_event_s_median": _median([r.get("first_event_s") for r in warm]),
        "thinking_chars_median": _median([r.get("thinking_chars") for r in ok]),
        "output_tokens_median": _median([r.get("output_tokens") for r in ok]),
        "input_tokens_median": _median([r.get("input_tokens") for r in ok]),
        "thinking_tokens_median": _median([r.get("thinking_tokens") for r in ok]),
        "usd_per_answer_median": round(statistics.median(costs), 6) if costs else None,
        "usd_total": round(sum(costs), 6) if costs else None,
        "tokens_per_s_median": _median([r.get("tokens_per_s") for r in ok]),
        "chars_median": _median([r.get("chars") for r in answered]),
        "verify_pass_rate": round(sum(1 for r in answered if r.get("verify_ok")) / len(answered), 3) if answered else None,
        "violations_per_answer": round(sum(r.get("violations") or 0 for r in answered) / len(answered), 2)
        if answered else None,
        "issue_kinds": dict(sorted(kinds.items(), key=lambda kv: -kv[1])),
        "cut_rate": round(sum(1 for r in ok if r.get("cut")) / len(ok), 3) if ok else None,
        "vram_before_mib": result.get("vram_before_mib"),
        "vram_peak_mib": max(vram) if vram else None,
        "placement": result.get("placement"),
        "stopped_early": result.get("stopped_early"),
    }


def summarize(meta: dict, results: list[dict], positions: list[dict]) -> dict:
    kinds: dict[str, int] = {}
    for p in positions:
        key = f"{p.get('label')}/{p.get('kind')}"
        kinds[key] = kinds.get(key, 0) + 1
    return {**meta, "position_mix": dict(sorted(kinds.items())), "configs": [summarize_config(r) for r in results]}


def _print_table(summary: dict) -> None:
    print(f"\n{'config':<34} {'cold ttft':>9} {'warm ttft':>9} {'total':>7} {'rep ttft':>8} {'tok/s':>6} "
          f"{'viol/ans':>8} {'pass':>5} {'cut':>5} {'vram':>6} {'gpu':>5} {'$/ans':>9}")
    for c in summary["configs"]:
        cold = (c["cold"] or {}).get("ttft_s")
        gpu = (c.get("placement") or {}).get("gpu_share")
        print(f"{c['name'][:34]:<34} {str(cold):>9} {str(c['warm_ttft_s']['median']):>9} "
              f"{str(c['warm_total_s']['median']):>7} {str(c['repeat_ttft_s']['median']):>8} "
              f"{str(c['tokens_per_s_median']):>6} "
              f"{str(c['violations_per_answer']):>8} {str(c['verify_pass_rate']):>5} {str(c['cut_rate']):>5} "
              f"{str(c['vram_peak_mib']):>6} {str(gpu):>5} {str(c.get('usd_per_answer_median')):>9}")


def _csv(text: str) -> list[str]:
    return [x.strip() for x in text.split(",") if x.strip()]


def main() -> None:
    utf8_stdout()
    from chess_tutor.config import private_root

    bench = private_root() / "bench"
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--provider")
    ap.add_argument("--models", help="comma list")
    ap.add_argument("--positions", type=int, default=12)
    ap.add_argument("--seed", type=int, default=SEED)
    ap.add_argument("--rounds", type=int, default=2)
    ap.add_argument("--locale", default="en")
    ap.add_argument("--question", default=None, help="default: the chat panel's why-was-it-bad preset")
    ap.add_argument("--think", default="unset",
                    help="Ollama, Anthropic: comma list of on|off|unset (unset sends nothing: the model's default)")
    ap.add_argument("--num-ctx", default="", help="Ollama: comma list; default OLLAMA_NUM_CTX or 8192")
    ap.add_argument("--cap-min", type=float, default=45.0, help="stop a configuration projected to run longer")
    ap.add_argument("--candidates", type=Path, default=private_root() / "eval" / "testset_candidates.json")
    ap.add_argument("--sheets", type=Path, default=None, help="fact-sheet cache (default under private/bench)")
    ap.add_argument("--out", type=Path, default=bench / "llm_compare.json")
    ap.add_argument("--summary", type=Path, default=None, help="FEN-free summary, e.g. docs/bench/<name>.json")
    ap.add_argument("--note", default="", help="free text kept in both outputs (e.g. where the model ran)")
    ap.add_argument("--from-raw", type=Path, default=None, help="only rebuild --summary from an earlier --out")
    args = ap.parse_args()

    if args.from_raw:
        raw = json.loads(args.from_raw.read_text(encoding="utf-8"))
        meta = {k: v for k, v in raw.items() if k not in ("positions_used", "results")}
        report(summarize(meta, raw["results"], raw["positions_used"]), args.summary)
        return
    if not args.provider or not args.models:
        ap.error("--provider and --models are required")

    thinks = _csv(args.think) or ["unset"]
    if any(t not in THINK for t in thinks):
        sys.exit(f"--think takes on, off or unset: {args.think}")
    num_ctxs: list[int | None] = [int(x) for x in _csv(args.num_ctx)] or [None]
    if args.provider not in THINK_PROVIDERS and thinks != ["unset"]:
        sys.exit("--think applies to the ollama and anthropic providers only")
    if args.provider != "ollama" and num_ctxs != [None]:
        sys.exit("--num-ctx applies to the ollama provider only")
    if not args.candidates.exists():
        sys.exit(f"No position set: {args.candidates}")

    api_key = stored_key(args.provider)
    # The fact sheets render text in the active locale; the engine cache goes to a temporary DB.
    os.environ["CHESS_TUTOR_LOCALE"] = args.locale
    tmp_dir = Path(tempfile.mkdtemp(prefix="llm_compare-"))
    os.environ["CHESS_TUTOR_DB"] = str(tmp_dir / "bench.db")
    from chess_tutor.db import close as close_db
    from chess_tutor.settings import get_settings, reset_settings

    reset_settings()
    if get_settings().db_path.resolve() == (REPO / "data" / "tutor.db").resolve():
        sys.exit("Not isolated from data/tutor.db.")
    try:
        run(args, thinks, num_ctxs, bench, api_key)
    finally:
        close_db()
        shutil.rmtree(tmp_dir, ignore_errors=True)


def stored_key(provider: str) -> str | None:
    """The key the app would use for `provider` (Settings page, else `.env`), read from the app's own settings folder
    without writing anything; None for providers without a key. Never print it."""
    from chess_tutor import app_settings

    return app_settings.api_key(provider) if app_settings.PROVIDERS.get(provider) else None


def run(args, thinks: list[str], num_ctxs: list[int | None], bench: Path, api_key: str | None = None) -> None:
    from chess_tutor.api.chat import MAX_TOKENS, TEMPERATURE
    from chess_tutor.llm import get_llm

    question = args.question or QUESTIONS.get(args.locale) or QUESTIONS["en"]
    entries = json.loads(args.candidates.read_text(encoding="utf-8"))
    positions = sample_positions(entries, args.positions, args.seed)
    sheets = build_sheets(positions, args.sheets or bench / f"llm_compare_sheets.{args.locale}.json")
    configs = configurations(_csv(args.models), thinks, num_ctxs)
    vram = VramSampler()
    meta = {"provider": args.provider, "positions": len(positions), "rounds": args.rounds, "locale": args.locale,
            "question": question, "temperature": None if args.provider == "anthropic" else TEMPERATURE,  # not sent
            "max_tokens": MAX_TOKENS, "budget": "chat",
            "cap_min": args.cap_min, "note": args.note}
    print(f"{len(configs)} configuration(s) × {len(positions)} positions × {args.rounds} rounds "
          f"= {len(configs) * len(positions) * args.rounds} LLM calls", flush=True)

    results: list[dict] = []
    raw = {**meta, "positions_used": positions, "results": results}

    def save() -> None:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(raw, ensure_ascii=False, indent=1), encoding="utf-8")

    def on_row(row: dict, result: dict) -> None:
        if not results or results[-1] is not result:
            results.append(result)
        save()
        print(f"  [r{row['round']} #{row['seq']}{' cold' if row['cold'] else ''}] ttft {row['ttft_s']} s · "
              f"total {row['total_s']} s · {row['output_tokens']} tok · {row['tokens_per_s']} tok/s · "
              f"viol {row.get('violations')} · cut {row['cut']}{' · $' + str(row['usd']) if row.get('usd') else ''}"
              f"{' · ' + row['error'][:160] if not row['ok'] else ''}", flush=True)

    for cfg in configs:
        llm = get_llm(args.provider, cfg["model"], api_key=api_key)
        placement = None
        if args.provider in THINK_PROVIDERS:
            llm.think = THINK[cfg["think"]]
        if args.provider == "anthropic":
            llm.client = llm.client.with_options(max_retries=0)
        if args.provider == "ollama":
            if cfg["num_ctx"]:
                llm.num_ctx = cfg["num_ctx"]
            ollama_unload(llm.base_url)
            placement = lambda llm=llm: ollama_placement(llm.base_url, llm.model)  # noqa: E731
        before = vram.read() if vram.available else None
        print(f"\n== {config_name(cfg)} (GPU memory before: {before} MiB)", flush=True)
        result = run_config(llm, cfg, positions, sheets, rounds=args.rounds, locale=args.locale, question=question,
                            temperature=TEMPERATURE, max_tokens=MAX_TOKENS, cap_s=args.cap_min * 60, vram=vram,
                            placement=placement, on_row=on_row)
        result["vram_before_mib"] = before
        if not results or results[-1] is not result:
            results.append(result)
        save()
        if result["stopped_early"]:
            print(f"  stopped early: {result['stopped_early']}", flush=True)
    if args.provider == "ollama" and configs:
        ollama_unload(get_llm("ollama", configs[0]["model"]).base_url)

    print(f"\nRaw: {args.out}")
    report(summarize(meta, results, positions), args.summary)


def report(summary: dict, path: Path | None) -> None:
    _print_table(summary)
    if path:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(summary, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
        print(f"Summary: {path}")


if __name__ == "__main__":
    main()
