"""Design -> Job (ordered, resampled, flow-shaped strokes in the griddle frame).

Steps: mirror for the flip -> per-layer stroke ordering (short travel) ->
uniform resampling -> learned XY registration -> learned flow profile.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass, field

import numpy as np

from .config import MachineConfig
from .geometry import Design, Layer, Stroke, arclength, resample
from .learning.learner import Learner


@dataclass
class PlannedStroke:
    layer: int
    order: int
    src_index: int
    cls: str
    role: str
    closed: bool
    target: np.ndarray        # where the bead should land (griddle mm)
    cmd: np.ndarray           # where the nozzle is commanded (registration-corrected)
    width: float
    speed: float
    flow: np.ndarray          # flow multiplier per sample
    repeat_key: str = ""

    @property
    def s(self):
        return arclength(self.target)


@dataclass
class Job:
    design: Design                     # served orientation
    griddle: Design                    # mirrored into the griddle frame (what the camera sees)
    layers: list                       # list[list[PlannedStroke]]
    shades: list
    dwell_s: list
    key: str
    accel: float
    stats: dict = field(default_factory=dict)


def design_key(design: Design) -> str:
    """Identity of a design for repeat-mode learning. Hashed relative to the design's
    own centre, so the same logo is recognised wherever the pan happens to sit."""
    c = np.asarray(design.center_mm, float)
    local = design.translated(-c[0], -c[1]).to_json()["layers"]
    blob = json.dumps(local, sort_keys=True).encode()
    return hashlib.sha1(blob).hexdigest()[:12]


def mirror_design(design: Design, cfg: MachineConfig) -> Design:
    if not cfg.mirror_for_flip:
        return design
    cx = design.center_mm[0]
    layers = [Layer([s.transformed(mirror_x_about=cx) for s in l.strokes], l.shade, l.name) for l in design.layers]
    return Design(layers, design.category, design.diameter_mm, design.center_mm, design.title, design.meta)


def _order_layer(strokes: list[Stroke], start_pos: np.ndarray, keep_order: bool):
    """Greedy nearest-neighbour ordering; open strokes may be reversed,
    closed strokes are rotated to start nearest the nozzle."""
    remaining = list(range(len(strokes)))
    pos = start_pos.copy()
    out = []
    while remaining:
        best = None
        candidates = remaining[:1] if keep_order else remaining
        for i in candidates:
            s = strokes[i]
            if s.closed:
                d = np.linalg.norm(s.pts - pos, axis=1)
                j = int(np.argmin(d))
                cand = (d[j], i, "rot", j)
            else:
                d0 = np.linalg.norm(s.pts[0] - pos)
                d1 = np.linalg.norm(s.pts[-1] - pos)
                cand = (d0, i, "fwd", 0) if d0 <= d1 else (d1, i, "rev", 0)
            if best is None or cand[0] < best[0]:
                best = cand
        _, i, how, j = best
        s = strokes[i]
        if how == "rot":
            s = Stroke(np.roll(s.pts, -j, axis=0), True, s.role, s.cls, s.width)
        elif how == "rev":
            s = s.reversed()
        out.append((i, s))
        pos = s.closed_pts()[-1]
        remaining.remove(i)
    return out


def plan(design: Design, cfg: MachineConfig, learner: Learner | None = None, repeat: bool = False) -> Job:
    learner = learner or Learner(path=None)
    gd = mirror_design(design, cfg)
    key = design_key(design)
    off = learner.offset()
    pos = np.asarray(cfg.park_mm, float)
    layers, shades, dwell = [], [], []
    total_len, total_vol, total_time = 0.0, 0.0, 0.0
    for li, layer in enumerate(gd.layers):
        planned = []
        keep = layer.shade == "light" or all(s.role == "fill" for s in layer.strokes)
        for k, (src, s) in enumerate(_order_layer(layer.strokes, pos, keep_order=keep)):
            ds = 1.0 if s.role == "line" else 2.0
            tgt = resample(s.closed_pts(), ds)
            if len(tgt) < 2:
                tgt = np.vstack([tgt, tgt + [0.3, 0]])
            v = cfg.speed_for(s.role)
            rkey = f"{key}:{li}:{src}" if repeat else None
            flow = learner.flow_profile(s.cls, s.role, tgt, v, cfg.accel_mm_s2, rkey)
            width = s.width or cfg.width_for(s.role)
            ps = PlannedStroke(li, k, src, s.cls, s.role, s.closed, tgt, tgt - off,
                               width, v, flow, f"{key}:{li}:{src}")
            planned.append(ps)
            L = arclength(tgt)[-1]
            total_len += L
            total_vol += float(np.sum(np.diff(arclength(tgt)) * 0.5 * (flow[1:] + flow[:-1]))) * width * cfg.bead_height_mm
            total_time += L / v + np.linalg.norm(tgt[0] - pos) / cfg.travel_speed_mm_s + 0.6
            pos = tgt[-1]
        layers.append(planned)
        shades.append(layer.shade)
        dwell.append(cfg.layer_dwell_s.get(layer.shade, 0.0) if li < len(gd.layers) - 1 else 0.0)
    total_time += sum(dwell)
    stats = {"path_mm": round(total_len), "batter_ml": round(total_vol / 1000, 1),
             "est_time_s": round(total_time), "strokes": sum(len(l) for l in layers),
             "fits_cartridge": total_vol < cfg.extruder.capacity_mm3}
    return Job(design, gd, layers, shades, dwell, key, cfg.accel_mm_s2, stats)
