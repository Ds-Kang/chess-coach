"""Integration smoke test of the web app API. Run with the server up.

Using curl from the shell garbles non-ASCII bodies on Windows and gives 400.
Calling directly with httpx avoids that, and SSE parsing is exact too.

Usage:
    python scripts/dev/smoke_api.py
    python scripts/dev/smoke_api.py --base http://127.0.0.1:8000 --chat
Without `--chat`, **the chat path that calls the LLM is skipped** (LLM calls only on request).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import httpx

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "backend"))
from chess_tutor.analysis.factsheet import SCHEMA  # noqa: E402

PASS, FAIL = "PASS", "FAIL"
results: list[tuple[str, str, str]] = []


def check(name: str, ok: bool, detail: str = "") -> bool:
    results.append((PASS if ok else FAIL, name, detail))
    print(f"  [{PASS if ok else FAIL}] {name}" + (f" — {detail}" if detail else ""), flush=True)
    return ok


def sse_events(client: httpx.Client, method: str, url: str, *, json_body=None, limit_s=60.0):
    """Parses SSE into (event, data, id). A buffer handles events cut at chunk boundaries."""
    out, buf, t0 = [], "", time.perf_counter()
    with client.stream(method, url, json=json_body, timeout=limit_s + 10) as r:
        if r.status_code != 200:
            r.read()
            return out, r.status_code, r.text
        for chunk in r.iter_text():
            buf += chunk
            while "\n\n" in buf:
                raw, buf = buf.split("\n\n", 1)
                name, data, eid = None, None, None
                for line in raw.splitlines():
                    if line.startswith(":"):
                        continue
                    if line.startswith("event:"):
                        name = line[6:].strip()
                    elif line.startswith("data:"):
                        data = (data or "") + line[5:].strip()
                    elif line.startswith("id:"):
                        eid = line[3:].strip()
                if name:
                    try:
                        data = json.loads(data) if data else None
                    except json.JSONDecodeError:
                        pass
                    out.append((name, data, eid, round(time.perf_counter() - t0, 3)))
            if time.perf_counter() - t0 > limit_s:
                break
    return out, 200, ""


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    ap.add_argument("--chat", action="store_true", help="also test the chat path that calls the LLM")
    args = ap.parse_args()
    c = httpx.Client(base_url=args.base, timeout=60.0)

    print("1) game list and details")
    r = c.get("/api/games", params={"limit": 3})
    check("GET /api/games", r.status_code == 200, f"{r.status_code}")
    items = r.json().get("items", [])
    if not check("the list has items", len(items) > 0, f"{len(items)}"):
        finish()                          # nothing to analyse; the rest needs a game
    check("the list has no pgn/tcn", all("pgn" not in i and "tcn" not in i for i in items))
    rapid = c.get("/api/games", params={"limit": 1, "time_class": "rapid"}).json().get("items", [])
    check("time class filter", bool(rapid) and rapid[0]["time_class"] == "rapid",
          rapid[0]["time_class"] if rapid else "none")
    gid = (rapid or items)[0]["id"]
    d = c.get(f"/api/games/{gid}")
    check("GET /api/games/{id}", d.status_code == 200)
    plies = d.json().get("plies", [])
    check("details have a ply array", isinstance(plies, list) and len(plies) > 0, f"{len(plies)} plies")
    check("plies have fen_after", bool(plies) and "fen_after" in plies[0])
    check("cursor pagination", "next_cursor" in r.json())
    if not plies:
        finish()

    print("\n2) one-off analysis and cache")
    fen = plies[min(20, len(plies) - 1)]["fen_after"]
    t0 = time.perf_counter()
    a1 = c.get("/api/positions/analysis", params={"fen": fen, "budget": "chat"})
    t_cold = time.perf_counter() - t0
    check("GET /api/positions/analysis", a1.status_code == 200, f"{a1.status_code} · {t_cold:.2f} s")
    body = a1.json() if a1.status_code == 200 else {}
    check("3 multipv lines", len(body.get("multipv", [])) == 3, str(len(body.get("multipv", []))))
    check("score within ±10 (pawns)", all(-10 <= m["score"] <= 10 for m in body.get("multipv", [])))
    t0 = time.perf_counter()
    a2 = c.get("/api/positions/analysis", params={"fen": fen, "budget": "chat"})
    t_warm = time.perf_counter() - t0
    # For an already cached position the first call is fast too, so check an absolute bound, not a comparison.
    check("second call is a cache hit", a2.json().get("cached") is True and t_warm < 0.1,
          f"{t_warm * 1000:.0f}ms · cached={a2.json().get('cached')}")

    print("\n3) progressive analysis stream")
    # A cached position ends with done right away (expected). Progressive events need a new position.
    import chess as _chess

    # With fixed moves, the second run of this script finds the position cached and gets done without depth events (a
    # false failure). Push 2 random moves to get a different position every time.
    import random as _random

    rng = _random.Random()
    probe = _chess.Board(fen)
    for _ in range(2):
        moves = list(probe.legal_moves)
        if not moves:
            break
        probe.push(rng.choice(moves))
    fresh_fen = probe.fen()
    url = "/api/positions/stream?" + str(httpx.QueryParams({"fen": fresh_fen, "budget": "chat"}))
    evs, code, _ = sse_events(c, "GET", url, limit_s=30)
    names = [e[0] for e in evs]
    check("stream 200", code == 200)
    check("depth events arrive (uncached position)", names.count("depth") >= 2, f"{names.count('depth')}")
    if evs:
        check("first number within 100 ms", evs[0][3] < 0.1, f"{evs[0][3] * 1000:.0f} ms")
    check("ends with done", names and names[-1] == "done", names[-1] if names else "none")
    cached_url = "/api/positions/stream?" + str(httpx.QueryParams({"fen": fen, "budget": "chat"}))
    evs2, _, _ = sse_events(c, "GET", cached_url, limit_s=20)
    check("cached position goes straight to done", [e[0] for e in evs2][-1:] == ["done"] and evs2[-1][3] < 0.3,
          f"{evs2[-1][3] * 1000:.0f} ms" if evs2 else "none")

    print("\n4) fact sheet")
    fs = c.get(f"/api/games/{gid}/factsheet", params={"ply": 20})
    check("GET factsheet", fs.status_code == 200, f"{fs.status_code}")
    sheet = fs.json() if fs.status_code == 200 else {}
    check(f"schema is {SCHEMA}", sheet.get("schema") == SCHEMA, str(sheet.get("schema")))
    for key in ("context", "engine", "threats", "features", "coverage"):
        check(f"section {key}", key in sheet)
    j = (sheet.get("engine") or {}).get("judgement") or {}
    check("judgement has near_threshold", "near_threshold" in j)
    check("judgement has honesty_text", bool(j.get("honesty_text")), str(j.get("honesty_text"))[:40])
    check("completeness: uncomputed sections are recorded in coverage", bool(sheet.get("coverage", {}).get("not_computed") is not None),
          f"{len(sheet.get('coverage', {}).get('not_computed') or [])} not computed")

    print("\n5) whole-game analysis job")
    job = c.post(f"/api/games/{gid}/jobs", json={"budget": "base"})
    check("POST job", job.status_code in (200, 201), f"{job.status_code}")
    if job.status_code in (200, 201):
        jid = job.json()["job_id"]
        t0 = time.perf_counter()
        evs, code, _ = sse_events(c, "GET", f"/api/jobs/{jid}/events", limit_s=180)
        names = [e[0] for e in evs]
        check("job SSE 200", code == 200)
        check("snapshot comes first", names and names[0] == "snapshot", names[0] if names else "none")
        check("progress events", names.count("progress") > 0, f"{names.count('progress')}")
        last = evs[-1] if evs else None
        elapsed = time.perf_counter() - t0
        check("ends with done", last and last[0] == "done", str(last[1]) if last else "none")
        n_plies = len(plies)
        check(f"one rapid game ({n_plies} plies) within 120 s", elapsed < 120, f"{elapsed:.1f} s")
        jd = c.get(f"/api/games/{gid}/judgements").json()
        check("judgements were stored", len(jd) > 0, f"{len(jd)}")
        near = [x for x in jd if x.get("near_threshold")]
        check("the near_threshold field exists", all("near_threshold" in x for x in jd),
              f"{len(near)} near a threshold")

    print("\n6) PGN paste")
    ongoing = '[Event "t"]\n[Result "*"]\n\n1. e4 e5 *'
    r = c.post("/api/games/import/pgn", json={"pgn": ongoing})
    check("refuses a game in progress", r.status_code >= 400, f"{r.status_code}")
    good = '[Event "t"]\n[White "a"]\n[Black "b"]\n[Result "1-0"]\n\n1. e4 e5 2. Qh5 Nc6 3. Bc4 Nf6 4. Qxf7# 1-0'
    r = c.post("/api/games/import/pgn", json={"pgn": good})
    check("accepts a finished game", r.status_code in (200, 201), f"{r.status_code} {r.text[:80]}")

    print("\n7) developer API")
    h = c.get("/api/dev/health")
    check("GET /api/dev/health", h.status_code == 200)
    hb = h.json() if h.status_code == 200 else {}
    check("does not call the LLM", hb.get("llm", {}).get("called") is False)
    check("engine pool stats", len(hb.get("engine", {}).get("pools", [])) == 2)
    p = c.get("/api/dev/perf")
    check("GET /api/dev/perf", p.status_code == 200)
    check("per-route aggregates", len(p.json().get("routes", [])) > 0 if p.status_code == 200 else False)
    b = c.get("/api/dev/bench/artifacts")
    check("GET /api/dev/bench/artifacts", b.status_code == 200,
          f"{len(b.json().get('artifacts', b.json()) if b.status_code == 200 else [])}")

    print("\n8) non-ASCII body round trip (encoding)")
    s = c.post("/api/chat/sessions", json={"game_id": gid, "ply": 20})
    check("POST /api/chat/sessions", s.status_code == 200, f"{s.status_code}")
    if s.status_code == 200:
        sid = s.json()["session_id"]
        if args.chat:
            print("   (--chat given: calls the LLM once)")
            evs, code, err = sse_events(c, "POST", f"/api/chat/sessions/{sid}/messages",
                                        json_body={"text": "Why is this move bad?"}, limit_s=90)
            names = [e[0] for e in evs]
            check("chat SSE 200", code == 200, err[:120])
            check("factsheet comes first", "factsheet" in names[:3], str(names[:4]))
            tmpl = next((e for e in evs if e[0] == "template"), None)
            check("template arrives within 1 s", tmpl is not None and tmpl[3] < 1.0,
                  f"{tmpl[3]:.2f} s" if tmpl else "none")
            check("template has an answer", bool(tmpl and (tmpl[1] or {}).get("text")),
                  ((tmpl[1] or {}).get("text") or "")[:50] if tmpl else "")
            check("deltas arrive", names.count("delta") > 0, f"{names.count('delta')}")
            check("ends with done", names and names[-1] == "done")
        else:
            check("chat session creation only (no LLM call)", True, "without --chat the LLM is not called")
    finish()


def finish() -> None:
    """Prints the summary and exits (1 if any check failed)."""
    n_fail = sum(1 for s, _, _ in results if s == FAIL)
    print(f"\n{'=' * 60}")
    print(f"{len(results)} in total · {len(results) - n_fail} passed · {n_fail} failed")
    if n_fail:
        print("\nFailed checks:")
        for s, name, detail in results:
            if s == FAIL:
                print(f"  - {name} — {detail}")
    sys.exit(1 if n_fail else 0)


if __name__ == "__main__":
    main()
