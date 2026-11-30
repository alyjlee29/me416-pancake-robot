"""Single-stroke block font designed for a fat batter bead.

Outline fonts would draw every letter twice (both edges); a single-stroke font
draws the centreline once. Glyphs live on a grid 6 units tall (cap height),
baseline at y=0. Each glyph = (width_units, [polyline, ...]).
Uppercase only - lowercase is mapped up (a 3-5 mm bead can't render lowercase
detail legibly at pancake scale).
"""
from __future__ import annotations

import numpy as np

from ..geometry import arc

CAP = 6.0


def _p(*pts):
    return np.array(pts, float)


def _cat(*parts):
    return np.vstack([np.asarray(p, float).reshape(-1, 2) for p in parts])


def _dot(x, y):
    # a very short stroke -> a round blob of batter
    return _p((x, y + 0.25), (x, y))


GLYPHS: dict[str, tuple[float, list[np.ndarray]]] = {
    "A": (4, [_p((0, 0), (2, 6), (4, 0)), _p((0.75, 2.2), (3.25, 2.2))]),
    "B": (3.6, [_cat(_p((0, 0), (0, 6), (2.1, 6)), arc(2.1, 4.5, 1.5, 90, -90),
                     arc(2.1, 1.5, 1.5, 90, -90), _p((0, 0))), _p((0, 3), (2.1, 3))]),
    "C": (4, [arc(2.2, 3, 2.2, 50, 310, ry=3)]),
    "D": (4, [_cat(_p((0, 0), (0, 6), (1.2, 6)), arc(1.2, 3, 2.8, 90, -90, ry=3), _p((0, 0)))]),
    "E": (3.5, [_p((3.5, 6), (0, 6), (0, 0), (3.5, 0)), _p((0, 3), (2.8, 3))]),
    "F": (3.5, [_p((3.5, 6), (0, 6), (0, 0)), _p((0, 3), (2.8, 3))]),
    "G": (4.2, [_cat(arc(2.2, 3, 2.2, 50, 360, ry=3), _p((2.4, 3)))]),
    "H": (4, [_p((0, 0), (0, 6)), _p((4, 0), (4, 6)), _p((0, 3), (4, 3))]),
    "I": (0, [_p((0, 0), (0, 6))]),
    "J": (3.6, [_cat(_p((3.6, 6), (3.6, 1.8)), arc(1.8, 1.8, 1.8, 0, -180, ry=1.8))]),
    "K": (3.8, [_p((0, 0), (0, 6)), _p((3.8, 6), (0, 2.2)), _p((1.3, 3.5), (3.8, 0))]),
    "L": (3.4, [_p((0, 6), (0, 0), (3.4, 0))]),
    "M": (5, [_p((0, 0), (0, 6), (2.5, 2.2), (5, 6), (5, 0))]),
    "N": (4, [_p((0, 0), (0, 6), (4, 0), (4, 6))]),
    "O": (4.4, [arc(2.2, 3, 2.2, 90, 450, n=40, ry=3)]),
    "P": (3.6, [_cat(_p((0, 0), (0, 6), (2.1, 6)), arc(2.1, 4.5, 1.5, 90, -90), _p((0, 3)))]),
    "Q": (4.4, [arc(2.2, 3, 2.2, 90, 450, n=40, ry=3), _p((2.6, 1.3), (4.4, -0.6))]),
    "R": (3.8, [_cat(_p((0, 0), (0, 6), (2.1, 6)), arc(2.1, 4.5, 1.5, 90, -90), _p((0, 3))),
                _p((1.9, 3), (3.8, 0))]),
    "S": (4, [_cat(arc(2, 4.5, 2, 25, 270, ry=1.5), arc(2, 1.5, 2, 90, -155, ry=1.5))]),
    "T": (4, [_p((0, 6), (4, 6)), _p((2, 6), (2, 0))]),
    "U": (4, [_cat(_p((0, 6), (0, 2)), arc(2, 2, 2, 180, 360, ry=2), _p((4, 6)))]),
    "V": (4, [_p((0, 6), (2, 0), (4, 6))]),
    "W": (5.4, [_p((0, 6), (1.3, 0), (2.7, 4.2), (4.1, 0), (5.4, 6))]),
    "X": (4, [_p((0, 0), (4, 6)), _p((0, 6), (4, 0))]),
    "Y": (4, [_p((0, 6), (2, 3), (4, 6)), _p((2, 3), (2, 0))]),
    "Z": (4, [_p((0, 6), (4, 6), (0, 0), (4, 0))]),
    "0": (4, [arc(2, 3, 2, 90, 450, n=40, ry=3)]),
    "1": (2.4, [_p((0, 4.6), (1.4, 6), (1.4, 0)), _p((0, 0), (2.8, 0))]),
    "2": (4, [_cat(arc(2, 4.2, 2, 160, -35, ry=1.8), _p((0, 0), (4, 0)))]),
    "3": (4, [_cat(arc(2, 4.5, 1.9, 150, -90, ry=1.5), arc(2, 1.5, 2, 90, -150, ry=1.5))]),
    "4": (4, [_p((3, 0), (3, 6), (0, 1.8), (4, 1.8))]),
    "5": (4, [_cat(_p((3.7, 6), (0.4, 6), (0.2, 3.3)), arc(2, 1.9, 2, 130, -155, ry=1.9))]),
    "6": (4, [_cat(arc(2.2, 3, 2.2, 65, 180, ry=3), arc(2, 1.9, 2, 180, 540, n=36, ry=1.9))]),
    "7": (4, [_p((0, 6), (4, 6), (1.4, 0))]),
    "8": (4, [_cat(arc(2, 4.5, 1.7, -90, 270, n=30, ry=1.5), arc(2, 1.5, 2, 90, 450, n=30, ry=1.5))]),
    "9": (4, [_cat(arc(2, 4.1, 2, 0, 360, n=36, ry=1.9), _p((4, 0)))]),
    "!": (0, [_p((0, 6), (0, 2)), _dot(0, 0)]),
    "?": (3.6, [_cat(arc(1.8, 4.3, 1.8, 160, -90, ry=1.7), _p((1.8, 1.8))), _dot(1.8, 0)]),
    ".": (0, [_dot(0, 0)]),
    ",": (0.4, [_p((0.4, 0.4), (0, -0.9))]),
    "'": (0, [_p((0, 6), (0, 4.6))]),
    "-": (2.6, [_p((0, 3), (2.6, 3))]),
    "+": (3, [_p((0, 3), (3, 3)), _p((1.5, 1.5), (1.5, 4.5))]),
    ":": (0, [_dot(0, 4), _dot(0, 0.6)]),
    "/": (3, [_p((0, 0), (3, 6))]),
    "&": (4, [_p((4, 0), (0.6, 4.2), (0.8, 5.6), (2, 6), (3, 5.2), (2.4, 4), (0.2, 1.8), (0.6, 0.3),
                 (2, 0), (3.8, 2.4))]),
    "#": (4, [_p((1.2, 0), (1.6, 6)), _p((2.6, 0), (3, 6)), _p((0, 2), (4, 2)), _p((0, 4), (4, 4))]),
    "♥": (4.8, [_cat(_p((2.4, 0)), arc(1.2, 4.3, 1.2, 200, 0), arc(3.6, 4.3, 1.2, 180, -20), _p((2.4, 0)))]),
}
SPACE_UNITS = 2.6
SUPPORTED = set(GLYPHS) | {" "}


def normalize_text(text: str) -> str:
    t = text.upper().replace("’", "'").replace("❤", "♥").replace("<3", "♥")
    return "".join(c for c in t if c in SUPPORTED or c == "\n")


def line_width_units(line: str, gap_units: float) -> float:
    w = 0.0
    chars = [c for c in normalize_text(line)]
    for i, c in enumerate(chars):
        w += SPACE_UNITS if c == " " else GLYPHS[c][0]
        if i < len(chars) - 1:
            w += gap_units
    return w


def render_line(line: str, gap_units: float) -> list[np.ndarray]:
    """Polylines (grid units) for one line, left edge at x=0, baseline y=0."""
    out, x = [], 0.0
    for c in normalize_text(line):
        if c == " ":
            x += SPACE_UNITS + gap_units
            continue
        w, strokes = GLYPHS[c]
        out += [s + np.array([x, 0.0]) for s in strokes]
        x += w + gap_units
    return out
