"""Preset shape library ("simple shapes" class + icons for mixed designs).

Every shape is defined in a unit box [-1, 1]^2 and returns:
  outline: list of (pts, closed)   -> dark detail layer
  details: list of (pts, closed)   -> dark detail layer (eyes, rays, ...)
  fill:    list of closed polygons -> medium shade fill
  silhouette: closed polygon used when the shape *is* the pancake (heart pancake)
"""
from __future__ import annotations

import numpy as np

from ..geometry import arc


def _closed(p):
    return (np.asarray(p, float), True)


def _open(p):
    return (np.asarray(p, float), False)


def _dot(x, y, s=0.04):
    return _open([[x, y + s], [x, y - s]])


def circle(n=72):
    return arc(0, 0, 1, 0, 360, n=n)[:-1]


def heart_poly(n=90):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    x = 16 * np.sin(t) ** 3
    y = 13 * np.cos(t) - 5 * np.cos(2 * t) - 2 * np.cos(3 * t) - np.cos(4 * t)
    p = np.c_[x, y]
    p -= (p.max(0) + p.min(0)) / 2
    return p / np.abs(p).max()


def star_poly(points=5, inner=0.45):
    a = np.radians(90 + np.arange(2 * points) * 180 / points)
    r = np.where(np.arange(2 * points) % 2 == 0, 1.0, inner)
    p = np.c_[r * np.cos(a), r * np.sin(a)]
    p[:, 1] -= (p[:, 1].max() + p[:, 1].min()) / 2
    return p


def _flower_poly(petals=6, n=180):
    t = np.linspace(0, 2 * np.pi, n, endpoint=False)
    r = 0.72 + 0.28 * np.cos(petals * t)
    return np.c_[r * np.cos(t), r * np.sin(t)]


def _shape(outline=(), details=(), fill=(), silhouette=None):
    outline = list(outline)
    return {"outline": outline, "details": list(details), "fill": list(fill),
            "silhouette": silhouette if silhouette is not None else (outline[0][0] if outline else circle())}


def _cake():
    t1 = np.array([[-0.85, -0.85], [0.85, -0.85], [0.85, -0.15], [-0.85, -0.15]])
    t2 = np.array([[-0.55, -0.15], [0.55, -0.15], [0.55, 0.3], [-0.55, 0.3]])
    candles = [_open([[x, 0.3], [x, 0.62]]) for x in (-0.3, 0.0, 0.3)]
    flames = [_dot(x, 0.8, 0.05) for x in (-0.3, 0.0, 0.3)]
    wave = np.c_[np.linspace(-0.85, 0.85, 25), -0.45 + 0.08 * np.sin(np.linspace(0, 6 * np.pi, 25))]
    sil = np.array([[-0.85, -0.85], [0.85, -0.85], [0.85, -0.15], [0.55, -0.15], [0.55, 0.85],
                    [-0.55, 0.85], [-0.55, -0.15], [-0.85, -0.15]])
    return _shape([_closed(t1), _closed(t2)], candles + flames + [_open(wave)], [t1, t2], sil)


def _cat():
    a = np.radians(np.linspace(55, -235, 50))
    head = np.c_[0.85 * np.cos(a), -0.1 + 0.8 * np.sin(a)]
    ears = np.array([[-0.6, 0.98], [-0.22, 0.6], [0.22, 0.6], [0.6, 0.98]])
    outline = np.vstack([head, ears])
    det = [_dot(-0.32, 0.12), _dot(0.32, 0.12),
           _open([[-0.1, -0.15], [0, -0.25], [0.1, -0.15]]),
           _open([[-0.25, -0.3], [-0.75, -0.2]]), _open([[0.25, -0.3], [0.75, -0.2]])]
    return _shape([_closed(outline)], det, [], outline)


def _sun():
    rays = []
    for k in range(8):
        a = np.radians(k * 45)
        rays.append(_open([[0.68 * np.cos(a), 0.68 * np.sin(a)], [0.98 * np.cos(a), 0.98 * np.sin(a)]]))
    disc = 0.5 * circle()
    return _shape([_closed(disc)], rays, [disc], 0.98 * circle())


def _smiley():
    face = circle()
    det = [_dot(-0.35, 0.3, 0.08), _dot(0.35, 0.3, 0.08), _open(arc(0, 0.05, 0.55, 205, 335, n=16))]
    return _shape([_closed(face)], det, [], face)


def _balloon():
    t = np.linspace(0, 2 * np.pi, 60, endpoint=False)
    body = np.c_[0.55 * np.cos(t), 0.3 + 0.65 * np.sin(t)]
    knot = np.array([[-0.08, -0.45], [0.08, -0.45], [0, -0.35]])
    y = np.linspace(-0.45, -1.0, 12)
    string = np.c_[0.07 * np.sin(np.linspace(0, 3 * np.pi, 12)), y]
    return _shape([_closed(body)], [_closed(knot), _open(string)], [body], body)


def _moon():
    outer = arc(0, 0, 1, 50, 310, n=40)
    inner = arc(0.35, 0, 0.82, 291, 69, n=30)
    p = np.vstack([outer, inner[1:-1]])
    return _shape([_closed(p)], [], [p], p)


def _tree():
    tri = np.array([[0, 1], [-0.45, 0.35], [-0.25, 0.35], [-0.65, -0.3], [-0.35, -0.3], [-0.85, -0.7],
                    [0.85, -0.7], [0.35, -0.3], [0.65, -0.3], [0.25, 0.35], [0.45, 0.35]])
    trunk = np.array([[-0.15, -0.7], [-0.15, -1], [0.15, -1], [0.15, -0.7]])
    return _shape([_closed(tri)], [_open(trunk)], [tri], tri)


def _snowman():
    c = circle(48)
    parts = [c * 0.55 + [0, -0.45], c * 0.4 + [0, 0.45]]
    det = [_dot(-0.13, 0.55), _dot(0.13, 0.55), _dot(0, -0.3), _dot(0, -0.55)]
    return _shape([_closed(p) for p in parts], det, parts, None) | {"silhouette": parts[0]}


def _house():
    body = np.array([[-0.7, -0.9], [0.7, -0.9], [0.7, 0.15], [0, 0.85], [-0.7, 0.15]])
    door = np.array([[-0.15, -0.9], [-0.15, -0.4], [0.15, -0.4], [0.15, -0.9]])
    window = np.array([[0.3, -0.2], [0.55, -0.2], [0.55, 0.05], [0.3, 0.05]])
    return _shape([_closed(body)], [_open(door), _closed(window)], [body], body)


def _fish():
    t = np.radians(np.linspace(200, 520, 48))
    body = np.c_[0.25 + 0.72 * np.cos(t), 0.48 * np.sin(t)]
    p = np.vstack([body, [[-0.98, 0.5], [-0.98, -0.5]]])
    gill = arc(0.25, 0, 0.3, 120, 240, n=10, ry=0.45)
    return _shape([_closed(p)], [_dot(0.6, 0.12), _open(gill)], [p], p)


def _paw():
    pad = arc(0, -0.35, 0.5, 0, 360, n=40, ry=0.42)[:-1]
    toes = [arc(x, y, 0.2, 0, 360, n=20, ry=0.25)[:-1] for x, y in ((-0.6, 0.25), (-0.22, 0.6), (0.22, 0.6), (0.6, 0.25))]
    return _shape([_closed(pad)] + [_closed(t) for t in toes], [], [pad] + toes, None) | {"silhouette": pad}


def _snowflake():
    det = []
    for k in range(6):
        a = np.radians(90 + k * 60)
        d = np.array([np.cos(a), np.sin(a)])
        n = np.array([-d[1], d[0]])
        det.append(_open([[0, 0], d]))
        det.append(_open([0.55 * d + 0.25 * n, 0.4 * d, 0.55 * d - 0.25 * n]))
    return _shape([], det, [], circle())


def _flower():
    p = _flower_poly()
    return _shape([_closed(p)], [_closed(0.22 * circle(24))], [p], p)


def _crown():
    p = np.array([[-0.9, -0.55], [-0.9, 0.55], [-0.45, 0.05], [0, 0.65], [0.45, 0.05], [0.9, 0.55], [0.9, -0.55]])
    return _shape([_closed(p)], [_open([[-0.9, -0.3], [0.9, -0.3]])], [p], p)


LIBRARY = {
    "circle": lambda: _shape([_closed(circle())], [], [circle()]),
    "heart": lambda: _shape([_closed(heart_poly())], [], [heart_poly()]),
    "star": lambda: _shape([_closed(star_poly())], [], [star_poly()]),
    "smiley": _smiley, "flower": _flower, "sun": _sun, "balloon": _balloon, "cake": _cake,
    "crown": _crown, "cat": _cat, "paw": _paw, "moon": _moon, "tree": _tree,
    "snowman": _snowman, "house": _house, "fish": _fish, "snowflake": _snowflake,
}
NAMES = sorted(LIBRARY)


def get(name: str) -> dict:
    if name not in LIBRARY:
        raise KeyError(f"unknown shape '{name}'. Known: {', '.join(NAMES)}")
    return LIBRARY[name]()
