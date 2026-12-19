"""DesignSpec -> Design (layers of strokes in the *served* orientation).

Pancake-art layering: dark details first (they cook longest -> darkest),
medium fills next, light base last. The planner mirrors everything because
the pancake is flipped before serving.
"""
from __future__ import annotations

import re

import cv2
import numpy as np

from ..config import DATA_DIR, MachineConfig
from ..geometry import Design, Layer, Stroke
from . import font, shapes
from .raster import (
    RasterFrame,
    concentric_fill,
    contour_strokes,
    inset,
    polys_to_mask,
    skeleton_strokes,
)
from .spec import UPLOAD_ID, DesignSpec, classify

UPLOAD_DIR = DATA_DIR / "uploads"
ICON_FRAC = {"small": 0.22, "medium": 0.34, "large": 0.55}


# ------------------------------------------------------------------ text

def _chord_half(R, y):
    return np.sqrt(max(R * R - y * y, 0.0))


def layout_text(lines, R, y_lo, y_hi, cfg: MachineConfig, warnings):
    """Fit text lines into the band [y_lo, y_hi] of a circle of radius R.
    Returns strokes (mm, relative to pancake centre)."""
    lines = [font.normalize_text(l).strip() for l in lines if font.normalize_text(l).strip()]
    if not lines:
        return []
    n = len(lines)
    best = None
    h = min(cfg.max_cap_height_mm, (y_hi - y_lo) / (n + 0.55 * (n - 1)))
    while h >= cfg.min_cap_height_mm - 1e-6:
        unit = h / font.CAP
        gap_u = max(1.5, (cfg.line_width_mm * 1.45) / unit)   # keep beads from merging
        lead = 0.55 * h
        block = n * h + (n - 1) * lead
        y_top = (y_lo + y_hi) / 2 + block / 2
        ok = True
        placed = []
        for i, line in enumerate(lines):
            base = y_top - h - i * (h + lead)
            w = font.line_width_units(line, gap_u) * unit
            half = min(_chord_half(R, base), _chord_half(R, base + h))
            if w / 2 > half:
                ok = False
                break
            placed.append((line, base, w, unit, gap_u))
        if ok:
            best = placed
            break
        h -= 0.5
    if best is None:
        warnings.append("Text is too long for this pancake size - it was shrunk below the legible minimum. "
                        "Try fewer words or a bigger pancake.")
        h = cfg.min_cap_height_mm
        unit = h / font.CAP
        gap_u = max(1.5, (cfg.line_width_mm * 1.45) / unit)
        lead = 0.55 * h
        block = n * h + (n - 1) * lead
        y_top = (y_lo + y_hi) / 2 + block / 2
        best = []
        for i, line in enumerate(lines):
            base = y_top - h - i * (h + lead)
            w = font.line_width_units(line, gap_u) * unit
            half = min(_chord_half(R, base), _chord_half(R, base + h))
            s = min(1.0, 2 * half / max(w, 1e-6))
            best.append((line, base, w * s, unit * s, gap_u))
    out = []
    for line, base, w, unit, gap_u in best:
        for poly in font.render_line(line, gap_u):
            out.append(Stroke(poly * unit + [-w / 2, base], role="line", cls="text"))
    return out


# ------------------------------------------------------------------ icons

def icon_strokes(name, size_mm, center, filled, cfg: MachineConfig):
    """Returns (detail strokes, fill strokes) for one icon, mm relative to pancake centre."""
    sh = shapes.get(name)
    s = size_mm / 2.0
    c = np.asarray(center, float)
    det = []
    for pts, closed in sh["outline"] + sh["details"]:
        det.append(Stroke(pts * s + c, closed=closed, role="line", cls="shape"))
    fills = []
    if filled and sh["fill"]:
        polys = [p * s + c for p in sh["fill"]]
        allp = np.vstack(polys)
        fr = RasterFrame.around(allp.min(0), allp.max(0), ppm=4.0)
        m = polys_to_mask(fr, polys)
        # stay inside the outline bead
        m = inset(m, fr, cfg.line_width_mm * 0.5)
        fills = concentric_fill(fr, m, cfg.fill_width_mm * 0.8)
        for f in fills:
            f.cls = "fill"
    return det, fills


# ------------------------------------------------------------------ logo / image

def load_image(image_id: str) -> np.ndarray:
    # image_id comes from the browser: only ids that name a file in UPLOAD_DIR are allowed
    # (an id like "../../x" or "/abs/path" would otherwise read any image on the computer)
    if not isinstance(image_id, str) or not re.fullmatch(UPLOAD_ID, image_id):
        raise FileNotFoundError("no uploaded image with that id")
    for ext in (".png", ".jpg", ".jpeg", ".bmp", ".webp"):
        p = UPLOAD_DIR / f"{image_id}{ext}"
        if p.exists():
            img = cv2.imread(str(p), cv2.IMREAD_UNCHANGED)
            if img is None:
                break
            if img.ndim == 3 and img.shape[2] == 4:      # transparent background -> white
                a = img[:, :, 3:4].astype(float) / 255
                img = (img[:, :, :3] * a + 255 * (1 - a)).astype(np.uint8)
            return img
    raise FileNotFoundError("no uploaded image with that id")


def image_to_mask(img: np.ndarray, invert=False) -> np.ndarray:
    g = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    g = cv2.GaussianBlur(g, (3, 3), 0)
    _, m = cv2.threshold(g, 0, 1, cv2.THRESH_BINARY_INV + cv2.THRESH_OTSU)
    if invert:
        m = 1 - m
    ys, xs = np.nonzero(m)
    if len(xs) == 0:
        raise ValueError("image has no dark foreground to trace")
    return m[ys.min():ys.max() + 1, xs.min():xs.max() + 1]


def logo_strokes(img: np.ndarray, box_mm: float, center, filled: bool, invert: bool, cfg: MachineConfig, warnings):
    m = image_to_mask(img, invert)
    h, w = m.shape
    scale = box_mm / max(h, w)                        # mm per source pixel
    ppm = 4.0
    fr = RasterFrame(np.asarray(center) - [w * scale / 2, h * scale / 2], ppm,
                     (int(h * scale * ppm) + 1, int(w * scale * ppm) + 1))
    mm = cv2.resize(m.astype(np.uint8), (fr.shape[1], fr.shape[0]), interpolation=cv2.INTER_NEAREST)
    mm = np.flipud(mm).copy()                          # image rows go down, mm Y goes up
    mm = cv2.morphologyEx(mm, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    wl = cfg.line_width_mm
    # Split the artwork by local thickness (morphological opening with a disc
    # of one bead width): regions at least ~2 beads wide get an outline bead
    # (+ fill); thinner features get ONE centre-line bead - outlining them would
    # put two beads closer than their width and they would merge into a blob.
    r = int(round(wl * ppm))
    disc = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))
    thick = cv2.morphologyEx(mm, cv2.MORPH_OPEN, disc)
    # tiny thick islands (e.g. where an anti-aliased ring bulges) would become
    # little outlined loops = blobs; leave them to the centre-line pass instead
    n, lab, stats, _ = cv2.connectedComponentsWithStats(thick, connectivity=8)
    tiny = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] < np.pi * (1.6 * wl * ppm) ** 2]
    if tiny:
        thick[np.isin(lab, tiny)] = 0
    outline = contour_strokes(fr, inset(thick, fr, wl * 0.5), min_len_mm=wl, role="line")
    small = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (5, 5))
    thin = (mm > 0) & (cv2.dilate(thick, small) == 0)
    thin = cv2.morphologyEx(thin.astype(np.uint8), cv2.MORPH_OPEN, cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3)))
    skel = skeleton_strokes(fr, thin, min_len_mm=wl * 1.2, width_range=(wl, 1.8 * wl))
    for s in outline + skel:
        s.cls = "logo"
    fills = []
    if filled:
        region = inset(thick, fr, wl * 0.9)
        fills = concentric_fill(fr, region, cfg.fill_width_mm * 0.8)
        for f in fills:
            f.cls = "fill"
    if len(outline) + len(skel) > 60:
        warnings.append("This image is very detailed; small features will blur together in batter.")
    return outline + skel, fills


# ------------------------------------------------------------------ main

def silhouette(spec: DesignSpec) -> np.ndarray:
    R = spec.diameter_mm / 2
    if spec.pancake_shape in ("circle", "none"):
        return shapes.circle(120) * R
    sil = np.asarray(shapes.get(spec.pancake_shape)["silhouette"], float)
    return sil / np.abs(sil).max() * R


def compose(spec: DesignSpec, cfg: MachineConfig) -> tuple[Design, list[str]]:
    spec = spec.validated()
    warnings: list[str] = []
    D = float(np.clip(spec.diameter_mm, cfg.min_diameter_mm, cfg.max_diameter_mm))
    if D != spec.diameter_mm:
        warnings.append(f"Pancake size clamped to {D:.0f} mm (machine limit).")
        spec = spec.model_copy(update={"diameter_mm": D})
    R = D / 2
    margin = cfg.fill_width_mm * 0.5 + cfg.line_width_mm + 2.0
    Ri = R - margin                       # content must stay inside the pancake
    if spec.pancake_shape not in ("circle", "none"):
        Ri *= 0.72                        # non-round pancakes have less usable room

    dark, medium = [], []
    if any(i.position == "border" for i in spec.icons):
        Ri -= ICON_FRAC["small"] * D * 0.62 + 3.0      # leave the rim for the border ring

    # icons by position
    border = [i for i in spec.icons if i.position == "border"]
    sides = [i for i in spec.icons if i.position in ("left", "right")]
    stack = ([i for i in spec.icons if i.position == "top"],
             [i for i in spec.icons if i.position == "center"],
             [i for i in spec.icons if i.position == "bottom"])

    has_text = bool(spec.text_lines)
    has_logo = bool(spec.image_id)
    blocks = []                           # (kind, payload, height)
    for icon in stack[0]:
        blocks.append(("icon", icon, ICON_FRAC[icon.size] * D * (0.8 if has_text or has_logo else 1)))
    if has_logo:
        blocks.append(("logo", None, (1.3 if not has_text else 0.75) * Ri))
    for icon in stack[1]:
        size = ICON_FRAC[icon.size] * D
        if not has_text and not has_logo and len(stack[1]) == 1 and not stack[0] and not stack[2]:
            size = min(2 * Ri * 0.95, ICON_FRAC["large"] * D * 1.4 if icon.size == "large" else size * 1.6)
        blocks.append(("icon", icon, size))
    if has_text:
        blocks.append(("text", spec.text_lines, None))
    for icon in stack[2]:
        blocks.append(("icon", icon, ICON_FRAC[icon.size] * D * 0.8))

    avail = 2 * Ri * 0.92
    fixed = sum(b[2] for b in blocks if b[2] is not None)
    text_n = len(spec.text_lines)
    text_need = (text_n * cfg.min_cap_height_mm * 1.3 + (text_n - 1) * 0.55 * cfg.min_cap_height_mm) if has_text else 0
    if fixed + text_need > avail and fixed > 0:
        k = max(0.3, (avail - text_need) / fixed)
        blocks = [(a, b, c * k if c is not None else None) for a, b, c in blocks]
        fixed *= k
    text_h = max(avail - fixed - 4.0 * (len(blocks) - 1), text_need) if has_text else 0
    total = fixed + text_h + 4.0 * (len(blocks) - 1)
    y = total / 2
    for kind, payload, h in blocks:
        hh = text_h if kind == "text" else h
        yc = y - hh / 2
        if kind == "icon":
            d, f = icon_strokes(payload.name, hh, (0, yc), payload.filled, cfg)
            dark += d
            medium += f
        elif kind == "logo":
            d, f = logo_strokes(load_image(spec.image_id), hh, (0, yc), spec.logo_filled, spec.logo_invert, cfg, warnings)
            dark += d
            medium += f
        else:
            side_room = 0.0
            if sides:
                side_room = ICON_FRAC["small"] * D * 0.9
            dark += layout_text(payload, Ri - side_room * 0.6, y - hh, y, cfg, warnings)
        y -= hh + 4.0

    for icon in sides:
        size = ICON_FRAC["small"] * D * 0.9
        x = (Ri - size / 2) * (-1 if icon.position == "left" else 1)
        d, f = icon_strokes(icon.name, size, (x, 0), icon.filled, cfg)
        dark += d
        medium += f

    if border:
        icon = border[0]
        size = ICON_FRAC["small"] * D * 0.62
        rr = Ri + 3.0 + size / 2
        n = max(5, int(2 * np.pi * rr / (size * 1.7)))
        for k in range(n):
            a = np.pi / 2 + 2 * np.pi * k / n
            d, f = icon_strokes(icon.name, size, (rr * np.cos(a), rr * np.sin(a)), False, cfg)
            dark += d

    for stroke in spec.freehand:
        p = np.asarray(stroke, float).reshape(-1, 2)
        if len(p) >= 1:
            dark.append(Stroke(p * Ri, role="line", cls="freehand"))

    # base pancake (light): fills the whole silhouette, drawn last
    light = []
    if spec.pancake_shape != "none":
        sil = silhouette(spec)
        fr = RasterFrame.around(sil.min(0), sil.max(0), ppm=3.0)
        light = concentric_fill(fr, polys_to_mask(fr, [sil]), cfg.fill_width_mm * 0.9)
        for s in light:
            s.cls = "fill"

    c = np.asarray(cfg.pancake_center_mm, float)
    shift = lambda ss: [s.transformed(offset=c) for s in ss]
    layers = [Layer(shift(dark), "dark", "details")]
    if medium:
        layers.append(Layer(shift(medium), "medium", "fills"))
    if light:
        layers.append(Layer(shift(light), "light", "base"))
    layers = [l for l in layers if l.strokes]
    title = spec.title or " ".join(spec.text_lines) or ", ".join(i.name for i in spec.icons) or "pancake"
    design = Design(layers, classify(spec), D, tuple(c), title,
                    {"spec": spec.model_dump(), "warnings": warnings})
    return design, warnings


def save_upload(data: bytes, suffix: str = ".png") -> str:
    import hashlib
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    image_id = hashlib.sha1(data).hexdigest()[:12]
    (UPLOAD_DIR / f"{image_id}{suffix.lower()}").write_bytes(data)
    return image_id
