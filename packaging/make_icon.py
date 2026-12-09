"""Render packaging/chess-tutor.ico from frontend/public/favicon.svg.

Each frame is a PNG drawn by a local headless Chrome or Edge at its exact size, on a transparent background, so small
frames are hinted by the browser rather than scaled down from one big bitmap. The .ico stores the PNGs as they are.
Usage (from the repo root): python packaging/make_icon.py [--browser <chrome.exe or msedge.exe>]
"""
from __future__ import annotations

import argparse
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
SVG = REPO / "frontend" / "public" / "favicon.svg"
ICO = REPO / "packaging" / "chess-tutor.ico"
SIZES = (16, 24, 32, 48, 64, 128, 256)
BROWSERS = (
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
)
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def find_browser(given: str | None) -> str:
    for candidate in ([given] if given else []) + list(BROWSERS) + [shutil.which("chrome") or "", shutil.which("msedge") or ""]:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("No Chrome or Edge found; pass --browser.")


def png_size(data: bytes) -> tuple[int, int]:
    if not data.startswith(PNG_SIGNATURE):
        raise ValueError("not a PNG")
    return struct.unpack(">II", data[16:24])


def render(browser: str, size: int, work: Path) -> bytes:
    page = work / f"icon{size}.html"
    page.write_text(
        "<!doctype html><html><head><style>html,body{margin:0;background:transparent;overflow:hidden}</style></head>"
        f'<body><img src="{SVG.as_uri()}" width="{size}" height="{size}" style="display:block"></body></html>',
        encoding="utf-8")
    out = work / f"icon{size}.png"
    subprocess.run([browser, "--headless=new", "--disable-gpu", "--hide-scrollbars", "--allow-file-access-from-files",
                    "--default-background-color=00000000", "--force-device-scale-factor=1",
                    f"--window-size={size},{size}", f"--screenshot={out}", page.as_uri()],
                   check=True, capture_output=True, timeout=60)
    data = out.read_bytes()
    if png_size(data) != (size, size):
        raise SystemExit(f"{size}px frame came out {png_size(data)}; the browser ignored --window-size.")
    return data


def pack_ico(frames: list[bytes]) -> bytes:
    """ICONDIR + one ICONDIRENTRY per PNG frame (width/height 0 means 256)."""
    header = struct.pack("<HHH", 0, 1, len(frames))
    offset = len(header) + 16 * len(frames)
    entries, blobs = b"", b""
    for data in frames:
        w, h = png_size(data)
        entries += struct.pack("<BBBBHHII", w % 256, h % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
        blobs += data
    return header + entries + blobs


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--browser", default=os.environ.get("CHESS_TUTOR_BROWSER"))
    ap.add_argument("--out", type=Path, default=ICO)
    args = ap.parse_args()
    browser = find_browser(args.browser)
    with tempfile.TemporaryDirectory() as tmp:
        frames = [render(browser, size, Path(tmp)) for size in SIZES]
    args.out.write_bytes(pack_ico(frames))
    print(f"{args.out}: {len(frames)} frames {', '.join(map(str, SIZES))} px")


if __name__ == "__main__":
    main()
