"""Raster helpers: polygons <-> masks, contour strokes, concentric fills and
centre-line skeletons. Used for fills, pancake bases and logo tracing.

A RasterFrame maps mm <-> pixel: px = (mm - origin) * ppm, image row 0 = max Y
is NOT used; we keep row = y (no flip) so masks are plain arrays indexed [y, x].
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ..geometry import Stroke, simplify


@dataclass
class RasterFrame:
    origin: np.ndarray      # mm of pixel (0,0) centre
    ppm: float              # pixels per mm
    shape: tuple            # (h, w)

    @classmethod
    def around(cls, lo, hi, ppm=4.0, pad=4.0):
        lo = np.asarray(lo, float) - pad
        hi = np.asarray(hi, float) + pad
        w = int(np.ceil((hi[0] - lo[0]) * ppm)) + 1
        h = int(np.ceil((hi[1] - lo[1]) * ppm)) + 1
        return cls(lo, ppm, (h, w))

    def to_px(self, pts):
        return (np.asarray(pts, float) - self.origin) * self.ppm

    def to_mm(self, px):
        return np.asarray(px, float) / self.ppm + self.origin


def polys_to_mask(frame: RasterFrame, polys, holes=()) -> np.ndarray:
    m = np.zeros(frame.shape, np.uint8)
    for p in polys:
        cv2.fillPoly(m, [np.round(frame.to_px(p) * 16).astype(np.int32)], 255, cv2.LINE_AA, shift=4)
    for p in holes:
        cv2.fillPoly(m, [np.round(frame.to_px(p) * 16).astype(np.int32)], 0, cv2.LINE_AA, shift=4)
    return (m > 127).astype(np.uint8)


def strokes_to_mask(frame: RasterFrame, strokes, width_mm: float) -> np.ndarray:
    """Rasterise strokes as round-capped beads of the given width."""
    m = np.zeros(frame.shape, np.uint8)
    th = max(1, int(round(width_mm * frame.ppm)))
    for s in strokes:
        p = np.round(frame.to_px(s.closed_pts() if isinstance(s, Stroke) else s) * 16).astype(np.int32)
        if len(p) == 1:
            p = np.vstack([p, p])
        cv2.polylines(m, [p], False, 255, th, cv2.LINE_AA, shift=4)
    return (m > 127).astype(np.uint8)


def contour_strokes(frame: RasterFrame, mask: np.ndarray, min_len_mm=3.0, eps_mm=0.25, role="line"):
    cs, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    out = []
    for c in cs:
        p = frame.to_mm(c[:, 0, :].astype(float))
        if len(p) < 3:
            continue
        p = simplify(np.vstack([p, p[:1]]), eps_mm)[:-1]
        s = Stroke(p, closed=True, role=role)
        if s.length >= min_len_mm:
            out.append(s)
    return out


def inset(mask: np.ndarray, frame: RasterFrame, d_mm: float) -> np.ndarray:
    dt = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5) / frame.ppm
    return (dt > d_mm).astype(np.uint8)


def concentric_fill(frame: RasterFrame, mask: np.ndarray, width_mm: float, spacing: float = 0.85,
                    start_inset: float | None = None, role="fill"):
    """Concentric rings filling a region. The first ring is inset by w/2 so the
    bead edge lands on the region boundary. Returned inner -> outer."""
    dt = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5) / frame.ppm
    level = width_mm / 2 if start_inset is None else start_inset
    rings = []
    step = width_mm * spacing
    while True:
        m = (dt > level).astype(np.uint8)
        if m.sum() == 0:
            break
        ring = contour_strokes(frame, m, min_len_mm=1.0, role=role)
        if not ring:
            break
        rings.append(ring)
        level += step
    # the very centre of a ring stack can leave a hole of up to ~step; add a dot
    if rings:
        core = np.unravel_index(np.argmax(dt), dt.shape)
        c = frame.to_mm(np.array([core[1], core[0]], float))
        if dt.max() > level - step + step * 0.45:
            rings.append([Stroke(np.array([c, c + [0.5, 0]]), role=role)])
    out = []
    for ring in reversed(rings):
        out.extend(ring)
    return out


_RING = [(-1, 0), (-1, 1), (0, 1), (1, 1), (1, 0), (1, -1), (0, -1), (-1, -1)]   # circular 8-neighbourhood


def _neighbours(skel, y, x):
    h, w = skel.shape
    # 4-neighbours first so walks follow staircases instead of cutting corners
    for dy, dx in ((-1, 0), (0, 1), (1, 0), (0, -1), (-1, 1), (1, 1), (1, -1), (-1, -1)):
        if 0 <= y + dy < h and 0 <= x + dx < w and skel[y + dy, x + dx]:
            yield y + dy, x + dx


def _crossing_number(skel):
    """Branches leaving each skeleton pixel (0->1 transitions around the ring).
    Unlike a raw neighbour count, diagonal 'staircase' steps count as 2, so a
    jagged 1-px line is not mistaken for a chain of junctions."""
    p = np.pad(skel.astype(np.int8), 1)
    h, w = skel.shape
    ring = [p[1 + dy:1 + dy + h, 1 + dx:1 + dx + w] for dy, dx in _RING]
    cn = sum(((ring[i] == 0) & (ring[(i + 1) % 8] == 1)).astype(np.int8) for i in range(8))
    return np.where(skel, cn, 0)


def skeleton_strokes(frame: RasterFrame, mask: np.ndarray, min_len_mm=2.0, eps_mm=0.3, role="line",
                     width_range: tuple | None = None):
    """Centre-line polylines of thin features (thinning + graph walk). If
    width_range=(lo, hi) is given each stroke gets width = local feature width
    clipped to that range."""
    if mask.sum() == 0:
        return []
    skel = cv2.ximgproc.thinning((mask * 255).astype(np.uint8)) > 0
    dt = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5) / frame.ppm
    deg = _crossing_number(skel)
    visited = np.zeros_like(skel)
    out = []

    def unvisited_nb(y, x):
        return [(ny, nx) for ny, nx in _neighbours(skel, y, x) if not visited[ny, nx]]

    chains = []

    def emit(path):
        if len(path) >= 2:
            chains.append(np.array(path))

    def walk_from(start, first):
        path = [start, first]
        visited[first] = True
        cur = first
        while deg[cur] == 2:
            nb = unvisited_nb(*cur)
            if not nb:
                if max(abs(cur[0] - start[0]), abs(cur[1] - start[1])) <= 1 and len(path) > 3:
                    path.append(start)                     # closed loop
                break
            cur = nb[0]
            visited[cur] = True
            path.append(cur)
        return path

    ys, xs = np.nonzero(skel)
    junctions = [(y, x) for y, x in zip(ys, xs) if deg[y, x] != 2]
    for start in junctions + list(zip(ys, xs)):   # endpoints/junctions first, then pure loops
        if visited[start] and deg[start] == 2:
            continue
        nbs = unvisited_nb(*start)
        if not nbs and not visited[start]:
            visited[start] = True
            emit([start, start])
            continue
        visited[start] = True
        for nb in nbs:
            if not visited[nb]:
                emit(walk_from(start, nb))

    # prune spurs (short chains ending in a free endpoint), then re-join chains
    # that meet end-to-end so a ring is one continuous bead, not 4 arcs + blobs
    tol = 2.5                                                   # px
    plen = lambda c: np.sum(np.linalg.norm(np.diff(c, axis=0), axis=1)) / frame.ppm
    ends = lambda c: (c[0], c[-1])

    def free(pt, me):
        return not any(o is not me and min(np.abs(pt - e).max() for e in ends(o)) <= tol for o in chains)
    chains = [c for c in chains if plen(c) >= min_len_mm or not (free(c[0], c) or free(c[-1], c))]
    merged = True
    while merged:
        merged = False
        for i in range(len(chains)):
            for j in range(i + 1, len(chains)):
                a, b = chains[i], chains[j]
                for A, B in ((a, b), (a, b[::-1]), (a[::-1], b), (a[::-1], b[::-1])):
                    if np.abs(A[-1] - B[0]).max() <= tol:
                        chains[i] = np.vstack([A, B[1:]])
                        chains.pop(j)
                        merged = True
                        break
                if merged:
                    break
            if merged:
                break
    for pix in chains:
        closed = len(pix) > 4 and np.abs(pix[0] - pix[-1]).max() <= tol
        pts = frame.to_mm(pix[:, ::-1].astype(float))
        pts = simplify(pts, eps_mm)
        if closed:
            pts = pts[:-1] if len(pts) > 3 else pts
        width = None
        if width_range:
            width = float(np.clip(2 * np.median(dt[pix[:, 0], pix[:, 1]]), *width_range))
        st = Stroke(pts, closed=closed and len(pts) > 2, role=role, width=width)
        if st.length >= min_len_mm:
            out.append(st)
    return out
