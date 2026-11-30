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
  prior), and the design is centred in the pan. The floor edge is used, not
  the rim: the rim sits ~45 mm higher, so perspective shifts it.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from ..config import MachineConfig
from .calibration import Calibration, CalibrationError
from .segment import segment

DOT_SPACING_MM = 55.0
BIG = (-1, -1)                       # grid cell of the larger orientation dot


def grid_mm(center) -> dict:
    c = np.asarray(center, float)
    return {(i, j): c + DOT_SPACING_MM * np.array([i, j], float) for i in (-1, 0, 1) for j in (-1, 0, 1)}


def dot_program(cfg: MachineConfig, center=None, small_mm3=40.0, big_mm3=130.0) -> list[str]:
    """G-code that pipes 9 dots: the nozzle stands still over each point, pushes
    a fixed volume, waits for the hose pressure to bleed off (so every blob is
    round and centred on its point), retracts, then moves on."""
    from ..gcode import GcodeWriter
    c = np.asarray(center if center is not None else cfg.pancake_center_mm, float)
    ext = cfg.extruder
    w = GcodeWriter(cfg)
    w.header(0, "calibration dots")
    for cell, p in grid_mm(c).items():
        w.emit(f"; dot {cell}")
        w.emit(f"G0 X{p[0]:.3f} Y{p[1]:.3f} F{cfg.travel_speed_mm_s * 60:.0f}")
        w.z_to(cfg.z.draw_mm)
        vol = big_mm3 if cell == BIG else small_mm3
        if cfg.gcode.valve_open:
            w.emit(cfg.gcode.valve_open)
            w.e_move(vol / ext.mm3_per_unit)
            w.dwell(max(1.0, 3.0 * ext.tau_s))
            w.emit(cfg.gcode.valve_close)
        else:
            w.e_move((ext.retract_mm3 + vol) / ext.mm3_per_unit)
            w.dwell(max(1.0, 3.0 * ext.tau_s))
            w.e_move(-ext.retract_mm3 / ext.mm3_per_unit)
        w.z_to(cfg.z.travel_mm)
    w.park()
    return w.lines


def _frame(cfg: MachineConfig):
    ppm = cfg.camera.rectified_px_per_mm
    margin = 10.0
    lo = np.array([-margin, -margin])
    size = (int((cfg.workspace_mm[0] + 2 * margin) * ppm), int((cfg.workspace_mm[1] + 2 * margin) * ppm))
    return lo, ppm, size


def solve_dots(before: np.ndarray, after: np.ndarray, cfg: MachineConfig, center=None,
               max_err_mm: float = 2.0) -> Calibration:
    """Find the 9 dots (difference of camera frames before/after dispensing) and
    solve the homography camera px -> machine mm."""
    c = np.asarray(center if center is not None else cfg.pancake_center_mm, float)
    mask = segment(after, before, min_blob_px=8)
    n, lab, stats, cents = cv2.connectedComponentsWithStats(mask, connectivity=8)
    if n - 1 < 9:
        raise CalibrationError(f"found {n - 1} batter dots, need 9 - is the camera seeing the pan?")
    idx = 1 + np.argsort(stats[1:, cv2.CC_STAT_AREA])[::-1][:9]      # the 9 biggest blobs (ignore drips)
    pts, areas = cents[idx], stats[idx, cv2.CC_STAT_AREA].astype(float)
    big = int(np.argmax(areas))
    ctr = int(np.argmin(np.linalg.norm(pts - pts.mean(0), axis=1)))
    if big == ctr or areas[big] < 1.6 * np.median(areas):
        raise CalibrationError("the big orientation dot didn't stand out from the other 8 - check that batter "
                               "flows freely and the camera sees the whole pan, then calibrate again")
    ring = [k for k in range(9) if k != ctr]
    # counter-clockwise in the machine sense: image v points down, so flip it
    ang = [np.arctan2(-(pts[k, 1] - pts[ctr, 1]), pts[k, 0] - pts[ctr, 0]) for k in ring]
    ring = [ring[k] for k in np.argsort(ang)]
    cells = [cell for cell in grid_mm(c) if cell != (0, 0)]
    cells.sort(key=lambda ij: np.arctan2(ij[1], ij[0]))
    r0, c0 = ring.index(big), cells.index(BIG)
    g = grid_mm(c)
    img_pts = [pts[ctr]] + [pts[ring[(r0 + k) % 8]] for k in range(8)]
    mm_pts = [g[(0, 0)]] + [g[cells[(c0 + k) % 8]] for k in range(8)]
    img_pts = np.asarray(img_pts, np.float64)
    mm_pts = np.asarray(mm_pts, np.float64)
    H, _ = cv2.findHomography(img_pts, mm_pts, 0)
    proj = cv2.perspectiveTransform(img_pts.reshape(-1, 1, 2), H).reshape(-1, 2)
    err = float(np.sqrt(np.mean(np.sum((proj - mm_pts) ** 2, axis=1))))
    if err > max_err_mm:
        raise CalibrationError(f"dot calibration residual {err:.2f} mm is too large - check the dots")
    lo, ppm, size = _frame(cfg)
    return Calibration(H, err, 9, lo, ppm, size)


def save_calibration(cal: Calibration, path: Path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"H_img2mm": cal.H_img2mm.tolist(), "reproj_err_mm": cal.reproj_err_mm,
                                "n_points": cal.n_markers, "lo": list(map(float, cal.lo)), "ppm": cal.ppm,
                                "size": list(cal.size)}, indent=1))


def load_calibration(path: Path) -> Calibration | None:
    if not path.exists():
        return None
    d = json.loads(path.read_text())
    return Calibration(np.asarray(d["H_img2mm"]), d["reproj_err_mm"], d["n_points"], np.asarray(d["lo"]),
                       d["ppm"], tuple(d["size"]))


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
                cands.append((np.linalg.norm(c_mm - nominal), c_mm, 2 * r / calib.ppm))
        if cands:
            _, c_mm, d_mm = min(cands, key=lambda t: t[0])
            return PanFix(True, c_mm, float(d_mm), f"pan found at ({c_mm[0]:.0f}, {c_mm[1]:.0f}) mm, "
                                                     f"floor Ø{d_mm:.0f} mm")
    return PanFix(False, nominal, cfg.pan.flat_diameter_mm,
                  "pan not found - using the nominal centre (is the pan under the camera?)")
