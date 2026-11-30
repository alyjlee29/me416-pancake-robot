"""Core geometric types: strokes, layers, designs.

Coordinates are millimetres in the griddle/machine frame (X right, Y away from
the user). A Stroke is one continuous bead of batter (nozzle down, flowing).
"""
from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np

SHADES = ("dark", "medium", "light")


@dataclass
class Stroke:
    pts: np.ndarray                 # (N, 2) mm
    closed: bool = False
    role: str = "line"              # "line" (detail) | "fill"
    cls: str = "shape"              # art class for learning: text|shape|logo|freehand|fill
    width: float | None = None      # bead width override (mm); None = config default for the role

    def __post_init__(self):
        self.pts = np.asarray(self.pts, dtype=float).reshape(-1, 2)
        self.closed = bool(self.closed)
        self.width = None if self.width is None else float(self.width)

    @property
    def length(self) -> float:
        p = self.closed_pts()
        return float(np.sum(np.linalg.norm(np.diff(p, axis=0), axis=1))) if len(p) > 1 else 0.0

    def closed_pts(self) -> np.ndarray:
        if self.closed and len(self.pts) > 2 and not np.allclose(self.pts[0], self.pts[-1]):
            return np.vstack([self.pts, self.pts[:1]])
        return self.pts

    def reversed(self) -> "Stroke":
        return Stroke(self.pts[::-1].copy(), self.closed, self.role, self.cls, self.width)

    def transformed(self, scale: float = 1.0, offset=(0.0, 0.0), mirror_x_about: float | None = None) -> "Stroke":
        p = self.pts * scale + np.asarray(offset)
        if mirror_x_about is not None:
            p = p.copy()
            p[:, 0] = 2 * mirror_x_about - p[:, 0]
        return Stroke(p, self.closed, self.role, self.cls, self.width)


@dataclass
class Layer:
    strokes: list
    shade: str = "dark"             # dark layers are drawn first and brown the most
    name: str = ""

    @property
    def length(self) -> float:
        return sum(s.length for s in self.strokes)


@dataclass
class Design:
    layers: list
    category: str = "shape"         # art class used for learning: text|shape|logo|freehand
    diameter_mm: float = 150.0
    center_mm: tuple = (110.0, 110.0)
    title: str = ""
    meta: dict = field(default_factory=dict)

    def all_strokes(self):
        for layer in self.layers:
            yield from layer.strokes

    def bounds(self):
        pts = np.vstack([s.pts for s in self.all_strokes()]) if any(True for _ in self.all_strokes()) else np.zeros((1, 2))
        return pts.min(axis=0), pts.max(axis=0)

    def translated(self, dx: float, dy: float) -> "Design":
        layers = [Layer([s.transformed(offset=(dx, dy)) for s in l.strokes], l.shade, l.name) for l in self.layers]
        c = (self.center_mm[0] + dx, self.center_mm[1] + dy)
        return Design(layers, self.category, self.diameter_mm, c, self.title, self.meta)

    def to_json(self) -> dict:
        return {
            "category": self.category, "diameter_mm": self.diameter_mm,
            "center_mm": list(self.center_mm), "title": self.title, "meta": self.meta,
            "layers": [{"shade": l.shade, "name": l.name,
                        "strokes": [{"pts": np.round(s.pts, 2).tolist(), "closed": s.closed, "role": s.role, "cls": s.cls, "width": s.width}
                                    for s in l.strokes]} for l in self.layers],
        }

    @classmethod
    def from_json(cls, d: dict) -> "Design":
        layers = [Layer([Stroke(np.array(s["pts"]), s.get("closed", False), s.get("role", "line"), s.get("cls", "shape"), s.get("width"))
                         for s in l["strokes"]], l.get("shade", "dark"), l.get("name", ""))
                  for l in d["layers"]]
        return cls(layers, d.get("category", "shape"), d.get("diameter_mm", 150.0),
                   tuple(d.get("center_mm", (110, 110))), d.get("title", ""), d.get("meta", {}))


# ---------------------------------------------------------------- helpers

def arc(cx, cy, r, a0_deg, a1_deg, n=None, ry=None):
    """Points on an (elliptic) arc, angles in degrees, CCW positive."""
    ry = r if ry is None else ry
    span = abs(a1_deg - a0_deg)
    n = n or max(4, int(span / 10) + 1)
    a = np.radians(np.linspace(a0_deg, a1_deg, n))
    return np.c_[cx + r * np.cos(a), cy + ry * np.sin(a)]


def resample(pts: np.ndarray, ds: float, closed: bool = False) -> np.ndarray:
    """Uniform arc-length resampling of a polyline."""
    p = np.asarray(pts, float)
    if closed and len(p) > 2 and not np.allclose(p[0], p[-1]):
        p = np.vstack([p, p[:1]])
    if len(p) < 2:
        return p.copy()
    seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
    keep = np.r_[True, seg > 1e-9]
    p = p[keep]
    if len(p) < 2:
        return p.copy()
    s = np.r_[0, np.cumsum(np.linalg.norm(np.diff(p, axis=0), axis=1))]
    n = max(2, int(np.ceil(s[-1] / ds)) + 1)
    t = np.linspace(0, s[-1], n)
    return np.c_[np.interp(t, s, p[:, 0]), np.interp(t, s, p[:, 1])]


def arclength(pts: np.ndarray) -> np.ndarray:
    return np.r_[0, np.cumsum(np.linalg.norm(np.diff(pts, axis=0), axis=1))]


def normals(pts: np.ndarray) -> np.ndarray:
    """Unit left-normals of a polyline (central differences)."""
    if len(pts) < 2:
        return np.zeros_like(pts)
    t = np.gradient(pts, axis=0)
    t /= np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
    return np.c_[-t[:, 1], t[:, 0]]


def turn_angles(pts: np.ndarray) -> np.ndarray:
    """Absolute turning angle (rad) at each vertex (0 at the ends)."""
    out = np.zeros(len(pts))
    if len(pts) < 3:
        return out
    a = pts[1:-1] - pts[:-2]
    b = pts[2:] - pts[1:-1]
    na = np.linalg.norm(a, axis=1)
    nb = np.linalg.norm(b, axis=1)
    cos = np.einsum("ij,ij->i", a, b) / np.maximum(na * nb, 1e-12)
    out[1:-1] = np.arccos(np.clip(cos, -1, 1))
    return out


def simplify(pts: np.ndarray, eps: float) -> np.ndarray:
    """Ramer-Douglas-Peucker."""
    pts = np.asarray(pts, float)
    if len(pts) < 3:
        return pts
    start, end = pts[0], pts[-1]
    d = end - start
    nd = np.linalg.norm(d)
    if nd < 1e-12:
        dist = np.linalg.norm(pts - start, axis=1)
    else:
        dist = np.abs(d[0] * (pts[:, 1] - start[1]) - d[1] * (pts[:, 0] - start[0])) / nd
    i = int(np.argmax(dist))
    if dist[i] > eps:
        left = simplify(pts[: i + 1], eps)
        right = simplify(pts[i:], eps)
        return np.vstack([left[:-1], right])
    return np.vstack([start, end])
