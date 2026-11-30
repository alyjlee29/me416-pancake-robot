"""Extruder system identification (run once when the batter system is built,
and again for each new batter recipe).

Draws long straight lines, measures bead width vs. time-since-start with the
camera and fits   w(t)/w_ss = 1 - exp(-(t - t_d)/tau)   for t > t_d,
giving the compliance time constant tau, dead time t_d and the steady-state
width ratio (= gain x nominal-height / real-height). The fitted tau/t_d become
the ILC's nominal plant model (better model -> faster learning).
"""
from __future__ import annotations

import numpy as np
from scipy.optimize import curve_fit

from ..config import MachineConfig
from ..geometry import Design, Layer, Stroke
from . import features as F


def step_test_design(cfg: MachineConfig, n_lines: int = 5, length: float = 150.0) -> Design:
    cx, cy = cfg.pancake_center_mm
    ys = np.linspace(cy - 60, cy + 60, n_lines)
    strokes = [Stroke(np.array([[cx - length / 2, y], [cx + length / 2, y]]), role="line", cls="sysid") for y in ys]
    return Design([Layer(strokes, "dark", "step test")], "sysid", 160.0, (cx, cy), "flow step test")


def _model(t, tau, td, k, a):
    """First-order fill-up from a head start a (stored volume left by the
    prime / previous stroke, as a fraction of the steady-state store)."""
    return k * np.where(t > td, 1 - (1 - a) * np.exp(-(t - td) / tau), a)


def identify(meas, cfg: MachineConfig) -> dict:
    """meas: TrialMeasurement from running step_test_design with learning off."""
    ts, ws = [], []
    for sm in meas.strokes:
        phi, t, v = F.features(sm.target_pts, sm.speed, cfg.accel_mm_s2)
        ok = sm.valid & (sm.width_meas > 0)
        # the first ~w/2 mm is the round start cap, not flow dynamics
        ok &= np.r_[0, np.cumsum(np.linalg.norm(np.diff(sm.target_pts, axis=0), axis=1))] > sm.width * 0.5
        T = t[-1]
        ok &= t < T - 1.0                               # ignore the end transient
        ts.append(t[ok])
        ws.append(sm.width_meas[ok] / sm.width)
    t = np.concatenate(ts)
    w = np.concatenate(ws)
    if len(t) < 20:
        raise ValueError("not enough valid width samples - is the camera seeing the lines?")
    (tau, td, k, a), _ = curve_fit(_model, t, w, p0=[0.4, 0.05, 1.0, 0.2],
                                   bounds=([0.02, 0.0, 0.2, 0.0], [5.0, 1.0, 3.0, 0.95]))
    resid = w - _model(t, tau, td, k, a)
    return {"tau_s": float(tau), "dead_s": float(td), "steady_width_ratio": float(k), "head_start": float(a),
            "fit_rms": float(np.sqrt(np.mean(resid ** 2))), "n": int(len(t))}
