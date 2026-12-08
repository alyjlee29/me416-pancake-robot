"""Compare what the camera saw with what we meant to draw.

Per stroke sample (every 1 mm along the path):
  width     = 2 * max(distance-transform) along the stroke normal
  lateral   = where along the normal that ridge is (registration error)
  valid     = no other bead close enough to contaminate the measurement
Per layer/trial: IoU, tolerance-F1, width error, XY offset, fill holes/spill
and a 0-100 quality score shown in the HMI and used for learning curves.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np
from scipy.ndimage import gaussian_filter1d, map_coordinates
from scipy.spatial import cKDTree

from ..design.raster import RasterFrame, strokes_to_mask
from ..geometry import Stroke, arclength, normals


@dataclass
class StrokeMeasurement:
    cls: str
    role: str
    repeat_key: str
    speed: float
    width: float
    target_pts: np.ndarray
    cmd_pts: np.ndarray
    width_meas: np.ndarray
    lateral: np.ndarray
    valid: np.ndarray
    rel_err: np.ndarray
    missed: np.ndarray | None = None   # no bead found within the search band where one should be (a gap)


@dataclass
class TrialMeasurement:
    strokes: list = field(default_factory=list)
    detail_iou: float | None = None
    detail_f1: float | None = None
    precision: float | None = None
    recall: float | None = None
    width_rel_rmse: float | None = None
    width_bias: float | None = None
    offset_mm: np.ndarray | None = None
    fill_holes: float | None = None
    fill_spill: float | None = None
    fill_error: float | None = None
    class_rms: dict = field(default_factory=dict)
    line_err_mm: float | None = None   # mean |distance| of the batter line from the planned one, where it was found
    line_found: float | None = None    # share of the line's samples where a bead was found (gaps lower it)
    score: float = 0.0

    def summary(self) -> dict:
        r = lambda x, n=3: None if x is None else round(float(x), n)
        return {"score": r(self.score, 1), "detail_iou": r(self.detail_iou), "detail_f1": r(self.detail_f1),
                "width_rel_rmse": r(self.width_rel_rmse), "width_bias": r(self.width_bias),
                "line_err_mm": r(self.line_err_mm), "line_found": r(self.line_found),
                "offset_mm": None if self.offset_mm is None else np.round(self.offset_mm, 2).tolist(),
                "fill_holes": r(self.fill_holes), "fill_spill": r(self.fill_spill),
                "class_rms": {k: r(v) for k, v in self.class_rms.items()}}


def rect_frame(calib) -> RasterFrame:
    return RasterFrame(np.asarray(calib.lo, float), calib.ppm, (calib.size[1], calib.size[0]))


def _validity(planned, widths):
    """Samples whose measurement could be contaminated by a neighbouring bead."""
    pts, sid, s_along, L, closed = [], [], [], [], []
    for k, ps in enumerate(planned):
        s = arclength(ps.target)
        pts.append(ps.target)
        sid.append(np.full(len(s), k))
        s_along.append(s)
        L.append(np.full(len(s), s[-1]))
        closed.append(np.full(len(s), ps.closed))
    P = np.vstack(pts)
    sid = np.concatenate(sid)
    s_al = np.concatenate(s_along)
    L = np.concatenate(L)
    cl = np.concatenate(closed)
    w = max(widths)
    tree = cKDTree(P)
    pairs = tree.query_pairs(r=1.6 * w, output_type="ndarray")
    bad = np.zeros(len(P), bool)
    if len(pairs):
        i, j = pairs[:, 0], pairs[:, 1]
        ds = np.abs(s_al[i] - s_al[j])
        ds = np.where(cl[i], np.minimum(ds, L[i] - ds), ds)
        conflict = (sid[i] != sid[j]) | (ds > 2.2 * w)
        bad[i[conflict]] = True
        bad[j[conflict]] = True
    out, start = [], 0
    for ps in planned:
        n = len(ps.target)
        out.append(~bad[start:start + n])
        start += n
    return out


def measure_lines(mask: np.ndarray, frame: RasterFrame, planned, width_bias_mm: float = 0.0) -> list[StrokeMeasurement]:
    """width_bias_mm: how much wider this camera reads a line than it is (camera.width_bias_mm); subtracted."""
    dt = cv2.distanceTransform(mask.astype(np.uint8), cv2.DIST_L2, 5) / frame.ppm
    valid_geo = _validity(planned, [ps.width for ps in planned]) if planned else []
    out = []
    for ps, vg in zip(planned, valid_geo):
        p = ps.target
        n = normals(p)
        R = max(2.0 * ps.width, 6.0)
        tt = np.arange(-R, R + 1e-9, 0.25)
        q = p[:, None, :] + tt[None, :, None] * n[:, None, :]          # (N, T, 2) mm
        px = frame.to_px(q.reshape(-1, 2))
        vals = map_coordinates(dt, [px[:, 1], px[:, 0]], order=1, mode="constant", cval=0.0).reshape(len(p), len(tt))
        j = vals.argmax(1)
        mx = vals[np.arange(len(p)), j]
        width = np.where(mx > 0, 2 * mx - 1.0 / frame.ppm - width_bias_mm, 0.0)
        # ridge centre = centroid of the top of the DT profile (argmax alone is
        # biased by the flat plateau a pixelised distance transform has)
        top = np.maximum(vals - (mx[:, None] - 0.75 / frame.ppm), 0)
        top *= np.abs(tt[None, :] - tt[j][:, None]) < 0.75 * ps.width     # this bead only
        lat_c = (top * tt[None, :]).sum(1) / np.maximum(top.sum(1), 1e-9)
        lat = np.where(mx > 0, lat_c, np.nan)
        edge = np.abs(tt[j]) > R - 1.0                                  # ridge found at the search limit
        valid = vg & ~edge
        missed = vg & edge                                              # nothing there, or only at the band's edge
        # pixel quantisation noise: average width over ~1 mm along the stroke
        if valid.sum() > 3:
            wv = np.where(valid, width, 0.0)
            num = gaussian_filter1d(wv, 1.0, mode="nearest")
            den = gaussian_filter1d(valid.astype(float), 1.0, mode="nearest")
            width = np.where(valid, num / np.maximum(den, 1e-6), width)
        rel = np.clip(width / ps.width - 1.0, -1.0, 2.0)
        out.append(StrokeMeasurement(ps.cls, ps.role, ps.repeat_key, ps.speed, ps.width, p, ps.cmd,
                                     width, lat, valid, rel, missed))
    return out


def estimate_offset(sms: list[StrokeMeasurement]) -> np.ndarray | None:
    N, o = [], []
    for sm in sms:
        ok = sm.valid & np.isfinite(sm.lateral) & (np.abs(sm.lateral) < sm.width)
        if ok.sum() == 0:
            continue
        N.append(normals(sm.target_pts)[ok])
        o.append(sm.lateral[ok])
    if not N:
        return None
    N = np.vstack(N)
    o = np.concatenate(o)
    if len(o) < 20 or np.linalg.cond(N.T @ N) > 1e3:
        return None
    d, *_ = np.linalg.lstsq(N, o, rcond=None)
    return d


def tolerance_scores(obs: np.ndarray, tgt: np.ndarray, frame: RasterFrame, tol_mm=1.0):
    k = int(round(2 * tol_mm * frame.ppm)) | 1
    se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (k, k))
    obs = obs.astype(bool)
    tgt = tgt.astype(bool)
    iou = (obs & tgt).sum() / max((obs | tgt).sum(), 1)
    prec = (obs & cv2.dilate(tgt.astype(np.uint8), se).astype(bool)).sum() / max(obs.sum(), 1)
    rec = (tgt & cv2.dilate(obs.astype(np.uint8), se).astype(bool)).sum() / max(tgt.sum(), 1)
    f1 = 2 * prec * rec / max(prec + rec, 1e-9)
    return float(iou), float(prec), float(rec), float(f1)


def target_mask(frame, planned, width_scale=1.0):
    m = np.zeros(frame.shape, np.uint8)
    for ps in planned:
        m |= strokes_to_mask(frame, [Stroke(ps.target)], ps.width * width_scale)
    return m


def finalize(meas: TrialMeasurement) -> TrialMeasurement:
    lat = [np.abs(sm.lateral[sm.valid & np.isfinite(sm.lateral)]) for sm in meas.strokes]
    lat = np.concatenate(lat) if lat else np.empty(0)
    meas.line_err_mm = float(lat.mean()) if lat.size else None
    miss = sum(int(sm.missed.sum()) for sm in meas.strokes if sm.missed is not None)
    meas.line_found = lat.size / (lat.size + miss) if lat.size + miss else None
    errs = [sm.rel_err[sm.valid] for sm in meas.strokes if sm.valid.any()]
    if errs:
        e = np.concatenate(errs)
        meas.width_rel_rmse = float(np.sqrt(np.mean(e ** 2)))
        meas.width_bias = float(np.mean(e))
        for cls in {sm.cls for sm in meas.strokes}:
            ce = [sm.rel_err[sm.valid] for sm in meas.strokes if sm.cls == cls and sm.valid.any()]
            if ce:
                meas.class_rms[cls] = float(np.sqrt(np.mean(np.concatenate(ce) ** 2)))
    parts, wts = [], []
    if meas.detail_f1 is not None:
        parts.append(meas.detail_f1); wts.append(0.5)
    if meas.width_rel_rmse is not None:
        parts.append(max(0.0, 1 - meas.width_rel_rmse / 0.6)); wts.append(0.3)
    if meas.fill_holes is not None:
        parts.append(max(0.0, 1 - 2 * (meas.fill_holes + meas.fill_spill))); wts.append(0.2)
    meas.score = 100 * float(np.dot(parts, wts) / sum(wts)) if wts else 0.0
    return meas
