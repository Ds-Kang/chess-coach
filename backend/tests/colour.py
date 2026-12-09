"""WCAG contrast helpers for the palette tests. A helper, not a test (its name does not start with `test_`)."""
from __future__ import annotations


def luminance(hex_colour: str) -> float:
    def lin(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    h = hex_colour.lstrip("#")
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return 0.2126 * lin(r) + 0.7152 * lin(g) + 0.0722 * lin(b)


def contrast(a: str, b: str) -> float:
    la, lb = sorted((luminance(a), luminance(b)), reverse=True)
    return (la + 0.05) / (lb + 0.05)


def over(hex_fg: str, alpha: float, hex_bg: str) -> str:
    """`hex_fg` at `alpha` painted over `hex_bg`."""
    fg = [int(hex_fg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    bg = [int(hex_bg.lstrip("#")[i:i + 2], 16) for i in (0, 2, 4)]
    return "#" + "".join(f"{round(f * alpha + b * (1 - alpha)):02X}" for f, b in zip(fg, bg))
