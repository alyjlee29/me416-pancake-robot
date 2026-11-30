"""Batter segmentation in rectified griddle images.

Preferred: background subtraction against a photo of the empty (hot) griddle
taken at the start of each pancake - robust to griddle texture and glare.
Fallback: Otsu threshold on lightness inside the griddle area.
"""
from __future__ import annotations

import cv2
import numpy as np


def _lab(img):
    return cv2.cvtColor(img, cv2.COLOR_BGR2LAB).astype(np.float32)


def batter_score(img: np.ndarray, background: np.ndarray | None) -> np.ndarray:
    lab = _lab(img)
    if background is not None:
        bg = _lab(background)
        d = lab - bg
        # batter is brighter (L up) and yellower (b up) than the steel/black griddle
        return 0.7 * np.maximum(d[..., 0], 0) + 0.6 * np.maximum(d[..., 2], 0) + 0.2 * np.abs(d[..., 1])
    return lab[..., 0] + 0.8 * (lab[..., 2] - 128)


def segment(img: np.ndarray, background: np.ndarray | None = None, roi: np.ndarray | None = None,
            min_blob_px: int = 12) -> np.ndarray:
    """Returns a uint8 0/1 mask of batter."""
    sc = batter_score(img, background)
    sc = cv2.GaussianBlur(sc, (0, 0), 0.8)
    vals = sc[roi > 0] if roi is not None else sc.ravel()
    v8 = np.clip(vals / max(vals.max(), 1e-6) * 255, 0, 255).astype(np.uint8)
    otsu, _ = cv2.threshold(v8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    thr = otsu / 255 * max(vals.max(), 1e-6)
    if background is not None:
        thr = max(thr, 18.0)            # never call sensor noise "batter"
    m = (sc > thr).astype(np.uint8)
    if roi is not None:
        m &= (roi > 0).astype(np.uint8)
    m = cv2.morphologyEx(m, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    m = cv2.morphologyEx(m, cv2.MORPH_CLOSE, np.ones((3, 3), np.uint8))
    n, lab, stats, _ = cv2.connectedComponentsWithStats(m, connectivity=8)
    small = np.where(stats[:, cv2.CC_STAT_AREA] < min_blob_px)[0]
    if len(small) > 1:
        m[np.isin(lab, small[small > 0])] = 0
    # fill bubble holes inside batter
    inv = (1 - m).astype(np.uint8)
    n, lab, stats, _ = cv2.connectedComponentsWithStats(inv, connectivity=4)
    holes = [i for i in range(1, n) if stats[i, cv2.CC_STAT_AREA] < 20]
    if holes:
        m[np.isin(lab, holes)] = 1
    return m
