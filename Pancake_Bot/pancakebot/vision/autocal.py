"""Marker-free camera calibration + pan finding.

The robot has no base (four legs straddling an induction hob), so there is
nowhere fixed to stick fiducials. Instead:

* Dot calibration (once per camera mounting / leg height): the machine
  dispenses a 3x3 grid of batter dots at known positions; the camera finds
  them and solves the image->machine homography. One corner dot is bigger,
  which fixes the grid's orientation even if the camera is mounted rotated.
  Because the dots are placed by the machine itself, any mechanical offset
  between commanded and actual position is absorbed into the calibration.

* Pan detection (every pancake): the edge of the pan's flat floor is found
  in the rectified image (Hough circle with the configured pan size as a
  prior, then refined with the configured floor radius), and the design is
  centred in the pan. The floor edge is used, not the rim: the rim sits 40 mm
  higher, so perspective enlarges and shifts it.
"""
from __future__ import annotations

import itertools
import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..config import MachineConfig
from .calibration import Calibration, CalibrationError, rect_bounds
from .segment import segment

DOT_SPACING_MM = 55.0
BIG = (-1, -1)                       # grid cell of the larger orientation dot


def grid_mm(center) -> dict:
    c = np.asarray(center, float)
    return {(i, j): c + DOT_SPACING_MM * np.array([i, j], float) for i in (-1, 0, 1) for j in (-1, 0, 1)}


def dot_program(cfg: MachineConfig, center=None, small_turns=0.3, big_turns=0.9) -> list[str]:
    """G-code that pipes 9 dots: the nozzle stands still over each point, turns the pump small_turns
    (big_turns for the orientation dot; pump units, 1 = one rotor turn) at its top speed
    (gcode.pump_max_steps_s), waits for the pressure in the pump tubing to bleed off (so every blob is round
    and centred on its point), retracts, then moves on. 0.3 turn made clean dots on the robot (10 Dec);
    1 turn made ~38 mm puddles, nearly touching on the 55 mm grid. The big dot gets 3x the batter: its
    area must come out >= 1.6x, and a small puddle's area grows slower than its volume (2x gave 1.55x in the sim)."""
    from ..gcode import GcodeWriter
    c = np.asarray(center if center is not None else cfg.pancake_center_mm, float)
    ext = cfg.extruder
    fast = cfg.pump_top_mm3_s()
    w = GcodeWriter(cfg)
    w.header(0, "calibration dots")
    for cell, p in grid_mm(c).items():
        w.emit(f"; dot {cell}")
        w.emit(f"G0 X{p[0]:.3f} Y{p[1]:.3f} F{cfg.travel_speed_mm_s * 60:.0f}")
        w.z_to(cfg.z.draw_mm)
        w.dwell(0.05)      # full stop first: straight after an XY move GRBL starts the pump at full speed and it stalls
        turns = big_turns if cell == BIG else small_turns
        if cfg.gcode.valve_open:
            w.emit(cfg.gcode.valve_open)
            w.e_move(turns, fast)
            w.dwell(max(1.0, 3.0 * ext.tau_s))
            w.emit(cfg.gcode.valve_close)
        else:
            w.e_move(turns, fast)
            w.dwell(max(1.0, 3.0 * ext.tau_s))
            w.e_move(-ext.retract_mm3 / ext.mm3_per_unit, fast)
        w.z_to(cfg.z.travel_mm)
    w.park()
    return w.lines


def simulated_dot_program(cfg: MachineConfig) -> list[str]:
    """Keep the nine dots separate in the simulated batter spread model."""
    return dot_program(cfg, small_turns=0.15, big_turns=0.45)


def _frame(cfg: MachineConfig):
    return rect_bounds(cfg)


def _geometry(cfg: MachineConfig) -> dict:
    """The configured machine geometry a calibration was made with."""
    return {"workspace_mm": [float(v) for v in cfg.workspace_mm],
            "pancake_center_mm": [float(v) for v in cfg.pancake_center_mm]}


def check_setup_photo(img: np.ndarray) -> None:
    """Stop before any batter is used if the empty-pan photo is blank (lens covered, no light, wrong camera)."""
    if cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).std() < 4.0:
        raise CalibrationError("the camera's photo of the empty pan is blank: uncover the lens, turn on a light or "
                               "pick the right camera (python scripts/camera_check.py --list), then calibrate again")


def find_pan_px(img: np.ndarray) -> tuple[float, float, float] | None:
    """The pan in camera pixels (x, y, radius), before any calibration: the strongest circle with a radius of
    0.15-0.5 of the picture's height. None if there is none."""
    gray = cv2.GaussianBlur(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), (0, 0), 2.0)
    s = min(gray.shape)
    c = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, dp=2, minDist=s / 4, param1=60, param2=45,
                         minRadius=int(0.15 * s), maxRadius=int(0.5 * s))
    return None if c is None else tuple(float(v) for v in c[0][0])


def _fit_grid(pts: np.ndarray, areas: np.ndarray, c: np.ndarray):
    """Match 9 blob centres to the grid, the biggest blob to the BIG corner, and fit camera px -> mm.
    (RMS residual mm, homography), or None if the biggest blob doesn't stand out as the orientation dot."""
    big = int(np.argmax(areas))
    ctr = int(np.argmin(np.linalg.norm(pts - pts.mean(0), axis=1)))
    if big == ctr or areas[big] < 1.6 * np.median(areas):
        return None
    ring = [k for k in range(9) if k != ctr]
    # counter-clockwise in the machine sense: image v points down, so flip it
    ang = [np.arctan2(-(pts[k, 1] - pts[ctr, 1]), pts[k, 0] - pts[ctr, 0]) for k in ring]
    ring = [ring[k] for k in np.argsort(ang)]
    cells = [cell for cell in grid_mm(c) if cell != (0, 0)]
    cells.sort(key=lambda ij: np.arctan2(ij[1], ij[0]))
    r0, c0 = ring.index(big), cells.index(BIG)
    g = grid_mm(c)
    img_pts = np.asarray([pts[ctr]] + [pts[ring[(r0 + k) % 8]] for k in range(8)], np.float64)
    mm_pts = np.asarray([g[(0, 0)]] + [g[cells[(c0 + k) % 8]] for k in range(8)], np.float64)
    H, _ = cv2.findHomography(img_pts, mm_pts, 0)
    proj = cv2.perspectiveTransform(img_pts.reshape(-1, 1, 2), H).reshape(-1, 2)
    return float(np.sqrt(np.mean(np.sum((proj - mm_pts) ** 2, axis=1)))), H


def solve_dots(before: np.ndarray, after: np.ndarray, cfg: MachineConfig, center=None,
               max_err_mm: float = 2.0) -> Calibration:
    """Find the 9 dots (difference of camera frames before/after dispensing) and
    solve the homography camera px -> machine mm. Dots are looked for only inside the pan, found in
    `before`, so a hand or sleeve that moves elsewhere in the picture isn't taken for one (the whole
    picture if no pan is found)."""
    c = np.asarray(center if center is not None else cfg.pancake_center_mm, float)
    roi = None
    pan = find_pan_px(before)
    if pan is not None:
        roi = np.zeros(before.shape[:2], np.uint8)
        cv2.circle(roi, (round(pan[0]), round(pan[1])), round(pan[2]), 1, -1)
    mask = segment(after, before, roi, min_blob_px=8)
    n, lab, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n - 1 < 9:
        raise CalibrationError(f"found {n - 1} batter dots, need 9 - is the camera seeing the pan?")
    # the 9 dots: of the 12 biggest blobs (smaller ones are drips), the 9 that line up best as the grid
    idx = 1 + np.argsort(stats[1:, cv2.CC_STAT_AREA])[::-1][:12]
    fits = [f for sub in itertools.combinations(idx, 9)
            if (f := _fit_grid(cents[list(sub)], stats[list(sub), cv2.CC_STAT_AREA].astype(float), c)) is not None]
    if not fits:
        raise CalibrationError("the big orientation dot didn't stand out from the other 8 - check that batter "
                               "flows freely and the camera sees the whole pan, then calibrate again")
    err, H = min(fits, key=lambda f: f[0])
    if err > max_err_mm:
        raise CalibrationError(f"dot calibration residual {err:.2f} mm is too large - check the dots")
    lo, ppm, size = _frame(cfg)
    return Calibration(H, err, 9, lo, ppm, size)


def save_calibration(cal: Calibration, path: Path, cfg: MachineConfig | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    d = {"H_img2mm": cal.H_img2mm.tolist(), "reproj_err_mm": cal.reproj_err_mm,
         "n_points": cal.n_markers, "lo": list(map(float, cal.lo)), "ppm": cal.ppm, "size": list(cal.size)}
    if cfg is not None:
        d["geometry"] = _geometry(cfg)
    path.write_text(json.dumps(d, indent=1))


def load_calibration(path: Path, cfg: MachineConfig | None = None,
                     same_geometry: bool = False) -> Calibration | None:
    """With cfg, the rectified frame follows the current config (the camera -> mm homography
    doesn't depend on it). same_geometry: return None if the calibration was made for another
    workspace or pan centre; used for simulated cameras, which are placed from the config, so
    they move when it changes."""
    if not path.exists():
        return None
    d = json.loads(path.read_text())
    if cfg is None:
        lo, ppm, size = np.asarray(d["lo"]), d["ppm"], tuple(d["size"])
    else:
        if same_geometry and d.get("geometry") != _geometry(cfg):
            return None
        lo, ppm, size = _frame(cfg)
    return Calibration(np.asarray(d["H_img2mm"]), d["reproj_err_mm"], d["n_points"], lo, ppm, size)


@dataclass
class PanFix:
    found: bool
    center_mm: np.ndarray
    flat_diameter_mm: float
    message: str


def detect_pan(rect: np.ndarray, calib: Calibration, cfg: MachineConfig, max_shift_mm: float = 70.0) -> PanFix:
    """Find the pan floor (a circle of the configured size) in a rectified image."""
    nominal = np.asarray(cfg.pancake_center_mm, float)
    r_mm = cfg.pan.flat_diameter_mm / 2
    gray = cv2.cvtColor(rect, cv2.COLOR_BGR2GRAY) if rect.ndim == 3 else rect
    gray = cv2.GaussianBlur(gray, (0, 0), 2.0)
    r_px = r_mm * calib.ppm
    circles = cv2.HoughCircles(gray, cv2.HOUGH_GRADIENT, dp=2, minDist=r_px, param1=50, param2=30,
                               minRadius=int(0.85 * r_px), maxRadius=int(1.15 * r_px))
    if circles is not None:
        cands = []
        for x, y, r in circles[0][:6]:
            c_mm = calib.lo + np.array([x, y]) / calib.ppm
            if np.linalg.norm(c_mm - nominal) <= max_shift_mm:
                cands.append((np.linalg.norm(c_mm - nominal), c_mm))
        if cands:
            _, c_mm = min(cands, key=lambda t: t[0])
            c_mm = _refine_floor(gray.astype(np.float32), calib, c_mm, r_mm)
            d_mm = cfg.pan.flat_diameter_mm
            return PanFix(True, c_mm, d_mm, f"pan found at ({c_mm[0]:.0f}, {c_mm[1]:.0f}) mm, floor Ø{d_mm:.0f} mm")
    return PanFix(False, nominal, cfg.pan.flat_diameter_mm,
                  "pan not found - using the nominal centre (is the pan under the camera?)")


def _refine_floor(gray: np.ndarray, calib: Calibration, c0_mm: np.ndarray, r_mm: float,
                  search_mm: float = 25.0, edge_mm: float = 2.0, step_cap: float = 12.0) -> np.ndarray:
    """The Hough circle may be the rim rather than the floor edge: the rim is higher, so it
    looks bigger and shifted toward the side away from the camera. With straight walls (the
    CAD's 10" pan) it falls inside the radius search band. Refine with the configured floor
    radius: the centre where a circle of that radius crosses a brightness step at the most
    angles, searched within search_mm of the Hough centre (1 mm grid, then 0.25 mm). Steps are
    capped at step_cap grey levels, so the bright rim line can't outvote a faint floor edge
    that runs all the way round. The score is flat for ~2 mm round the true centre, so the middle of that
    flat top is taken, not its first point."""
    a = np.linspace(0, 2 * np.pi, 180, endpoint=False)
    ring = np.c_[np.cos(a), np.sin(a)]
    r, d = r_mm * calib.ppm, edge_mm * calib.ppm

    def best(c, half_mm, step_mm):
        g = np.arange(-half_mm, half_mm + 1e-9, step_mm) * calib.ppm
        C = np.stack(np.meshgrid(g, g), -1).reshape(-1, 2) + c

        def sample(rad):
            xy = C[:, None, :] + rad * ring[None, :, :]
            return cv2.remap(gray, xy[..., 0].astype(np.float32), xy[..., 1].astype(np.float32),
                             cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        s = np.minimum(np.abs(sample(r + d) - sample(r - d)), step_cap).mean(1)
        k = int(np.argmax(s))
        top = (s >= 0.99 * s[k]) & (np.linalg.norm(C - C[k], axis=1) <= 3.0 * calib.ppm)
        return C[top].mean(0)

    c = best(calib.mm_to_rect_px(c0_mm), search_mm, 1.0)
    c = best(c, 3.0, 0.25)
    return calib.lo + c / calib.ppm
