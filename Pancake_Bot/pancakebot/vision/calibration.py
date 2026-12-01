"""Camera -> griddle calibration with ArUco fiducials.

Four markers at known positions on the machine frame give a homography from
image pixels to griddle millimetres every frame (so a bumped camera is
self-correcting). Rectified images use row = y (row 0 at y = y0), matching the
simulator and planner masks; flip vertically only for display.
"""
from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from ..config import MachineConfig


@dataclass
class Calibration:
    H_img2mm: np.ndarray
    reproj_err_mm: float
    n_markers: int
    lo: np.ndarray            # rectified frame origin (mm)
    ppm: float
    size: tuple               # (w, h) px

    def rectify(self, img: np.ndarray) -> np.ndarray:
        A = np.array([[self.ppm, 0, -self.ppm * self.lo[0]], [0, self.ppm, -self.ppm * self.lo[1]], [0, 0, 1]])
        return cv2.warpPerspective(img, A @ self.H_img2mm, self.size, flags=cv2.INTER_LINEAR)

    def img_to_mm(self, px: np.ndarray) -> np.ndarray:
        p = cv2.perspectiveTransform(np.asarray(px, np.float64).reshape(-1, 1, 2), self.H_img2mm)
        return p.reshape(-1, 2)

    def mm_to_rect_px(self, mm: np.ndarray) -> np.ndarray:
        return (np.asarray(mm, float) - self.lo) * self.ppm


class CalibrationError(RuntimeError):
    pass


def rect_bounds(cfg: MachineConfig, margin_mm: float = 10.0):
    """Rectified-image frame (origin mm, px/mm, (w, h) px): the nozzle travel plus the whole pan
    around its nominal centre. On the prototype the pan is wider than the X travel, and pan
    detection needs to see the full floor edge."""
    W, H = cfg.workspace_mm
    c = np.asarray(cfg.pancake_center_mm, float)
    R = cfg.pan.rim_diameter_mm / 2 + margin_mm
    lo = np.minimum([-margin_mm, -margin_mm], c - R)
    hi = np.maximum([W + margin_mm, H + margin_mm], c + R)
    ppm = cfg.camera.rectified_px_per_mm
    size = (int((hi[0] - lo[0]) * ppm), int((hi[1] - lo[1]) * ppm))
    return lo, ppm, size


def marker_corners_mm(cfg: MachineConfig) -> dict[int, np.ndarray]:
    """Marker corners in mm, in ArUco order (TL, TR, BR, BL of the printed marker),
    for markers placed upright when viewed from above with +Y = 'up'."""
    s = cfg.camera.marker_size_mm / 2
    out = {}
    for mid, (x, y) in cfg.camera.marker_centers_mm.items():
        out[int(mid)] = np.array([[x - s, y + s], [x + s, y + s], [x + s, y - s], [x - s, y - s]])
    return out


def detect(img: np.ndarray, cfg: MachineConfig):
    d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, cfg.camera.aruco_dict))
    params = cv2.aruco.DetectorParameters()
    params.cornerRefinementMethod = cv2.aruco.CORNER_REFINE_SUBPIX
    det = cv2.aruco.ArucoDetector(d, params)
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    corners, ids, _ = det.detectMarkers(gray)
    return corners, (ids.ravel().tolist() if ids is not None else [])


def calibrate(img: np.ndarray, cfg: MachineConfig, margin_mm: float = 10.0) -> Calibration:
    corners, ids = detect(img, cfg)
    known = marker_corners_mm(cfg)
    src, dst = [], []
    for c, i in zip(corners, ids):
        if i in known:
            src.append(c.reshape(4, 2))
            dst.append(known[i])
    if len(src) < 2:
        raise CalibrationError(f"need >= 2 fiducial markers, found ids {ids}")
    src = np.vstack(src).astype(np.float64)
    dst = np.vstack(dst).astype(np.float64)
    H, _ = cv2.findHomography(src, dst, 0)
    proj = cv2.perspectiveTransform(src.reshape(-1, 1, 2), H).reshape(-1, 2)
    err = float(np.sqrt(np.mean(np.sum((proj - dst) ** 2, axis=1))))
    lo, ppm, size = rect_bounds(cfg, margin_mm)
    return Calibration(H, err, len(src) // 4, lo, ppm, size)
