"""Is the bundled "universal" engine build slower than an AVX2/BMI2 build? Measures each build's `compiler` output, bench
NPS (Threads 1 and 8, median of --repeat), CPU AVX2/BMI2 support and (--check-releases) other official builds.
Keep --extra comparison builds out of tools/: `find_engine()` takes the first stockfish*.exe from an rglob.
Usage: python scripts/bench/h14_engine_build.py --repeat 3 --check-releases  (writes docs/bench/h14_engine_build.json)
"""
from __future__ import annotations

import argparse
import json
import platform
import re
import statistics
import subprocess
import time
from pathlib import Path

from _benchkit import utf8_stdout

utf8_stdout()

REPO = Path(__file__).resolve().parents[2]
OUT = REPO / "docs" / "bench" / "h14_engine_build.json"
RELEASES = "https://api.github.com/repos/official-stockfish/Stockfish/releases/latest"
BENCH_NODES = re.compile(r"Nodes searched\s*[:=]\s*(\d+)")
BENCH_NPS = re.compile(r"Nodes/second\s*[:=]\s*(\d+)")


def run_uci(exe: Path, commands: list[str], timeout: float) -> str:
    proc = subprocess.run([str(exe)], input="\n".join(commands) + "\n",
                          capture_output=True, text=True, timeout=timeout)
    return proc.stdout + proc.stderr


def compiler_info(exe: Path) -> dict:
    out = run_uci(exe, ["uci", "compiler", "quit"], 60)
    fields = {}
    for line in out.splitlines():
        if ":" in line and any(line.startswith(k) for k in
                               ("Compiled by", "Compilation architecture", "Compilation settings",
                                "Compiler __VERSION__")):
            key, _, value = line.partition(":")
            fields[key.strip()] = value.strip()
    name = next((ln.split("id name", 1)[1].strip() for ln in out.splitlines() if ln.startswith("id name")), None)
    return {"id_name": name, **fields}


def bench(exe: Path, threads: int, hash_mb: int, depth: int, repeat: int, timeout: float, verbose: bool) -> dict:
    """Stockfish's built-in bench uses a fixed position set, so builds compare directly."""
    runs = []
    for i in range(repeat):
        t0 = time.perf_counter()
        out = run_uci(exe, [f"bench {hash_mb} {threads} {depth}", "quit"], timeout)
        elapsed = time.perf_counter() - t0
        nodes = BENCH_NODES.search(out)
        nps = BENCH_NPS.search(out)
        run = {"seconds": round(elapsed, 3),
               "nodes": int(nodes.group(1)) if nodes else None,
               "nps": int(nps.group(1)) if nps else None}
        runs.append(run)
        if verbose:
            shown = format(run["nps"], ",") if run["nps"] else "?"
            print(f"    bench T{threads} #{i + 1}/{repeat}: {shown} nps ({run['seconds']:.2f} s)", flush=True)
    good = [r["nps"] for r in runs if r["nps"]]
    return {"threads": threads, "hash": hash_mb, "depth": depth, "runs": runs,
            "nps_median": int(statistics.median(good)) if good else None,
            "nps_max": max(good) if good else None,
            "nodes": runs[0]["nodes"] if runs else None}


def cpu_features() -> dict:
    """CPU model is printed but not written to the JSON: machine specs stay out of tracked files."""
    info = {"machine": platform.machine()}
    try:  # standard Windows tools only
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command",
             "(Get-CimInstance Win32_Processor | Select-Object -First 1)."
             "Name + ' | cores=' + (Get-CimInstance Win32_Processor | "
             "Select-Object -First 1).NumberOfCores"],
            capture_output=True, text=True, timeout=60)
        info["cpu_name"] = out.stdout.strip() or None
    except Exception as exc:  # noqa: BLE001
        info["cpu_name_error"] = str(exc)
    return info


def check_releases(timeout: float) -> dict:
    try:
        import httpx

        data = httpx.get(RELEASES, timeout=timeout,
                         headers={"User-Agent": "chess-coach-bench"}).json()
    except Exception as exc:  # noqa: BLE001
        return {"error": f"{type(exc).__name__}: {exc}"}
    windows = [a["name"] for a in data.get("assets", []) if "windows" in a["name"]]
    return {"tag": data.get("tag_name"), "windows_assets": windows,
            "x86_64_variants": sorted({a.split("x86-64-", 1)[1].removesuffix(".zip")
                                       for a in windows if "x86-64-" in a})}


def _rel(path: Path) -> str:
    """Relative to the repo when inside it, so no absolute path (user folder name) lands in the public tree."""
    try:
        return path.resolve().relative_to(REPO).as_posix()
    except ValueError:
        return str(path)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--extra", nargs="*", type=Path, default=[],
                    help="path of another build to compare (keep it outside tools/)")
    ap.add_argument("--threads", nargs="*", type=int, default=[1, 8])
    ap.add_argument("--repeat", type=int, default=3, help="bench repetitions (the median is used)")
    ap.add_argument("--depth", type=int, default=13, help="bench depth. The default 13 is Stockfish's default")
    ap.add_argument("--hash", type=int, default=256)
    ap.add_argument("--timeout", type=float, default=600.0)
    ap.add_argument("--check-releases", action="store_true", help="look up the official release asset list")
    ap.add_argument("--out", type=Path, default=OUT)
    args = ap.parse_args()

    builds = [p for p in (REPO / "tools").rglob("stockfish*.exe")] + list(args.extra)
    if not builds:
        raise SystemExit("No engine to compare.")

    cpu = cpu_features()
    print(f"CPU: {cpu.pop('cpu_name', None)}", flush=True)
    results = {"cpu": cpu, "builds": []}
    if args.check_releases:
        results["releases"] = check_releases(30.0)
        print(f"releases: {json.dumps(results['releases'], ensure_ascii=False)}", flush=True)

    for exe in builds:
        print(f"\n[{exe.name}]", flush=True)
        entry = {"path": _rel(exe), "name": exe.name, "compiler": compiler_info(exe), "bench": []}
        print(f"  {json.dumps(entry['compiler'], ensure_ascii=False)}", flush=True)
        for threads in args.threads:
            entry["bench"].append(bench(exe, threads, args.hash, args.depth, args.repeat, args.timeout, True))
        results["builds"].append(entry)

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"args": vars(args) | {"out": _rel(args.out), "extra": [_rel(p) for p in args.extra]},
                                    "results": results}, ensure_ascii=False, indent=1, default=str), encoding="utf-8")

    print("\n=== Summary ===", flush=True)
    for entry in results["builds"]:
        arch = entry["compiler"].get("Compilation architecture", "?")
        nps = {b["threads"]: b["nps_median"] for b in entry["bench"]}
        print(f"{entry['name']}: arch={arch} · bench nps median "
              + " · ".join(f"T{t}={n:,}" for t, n in nps.items() if n), flush=True)
    print(f"\nSaved: {args.out}", flush=True)


if __name__ == "__main__":
    main()
