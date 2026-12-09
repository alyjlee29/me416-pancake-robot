"""Extruder system identification (run once when the batter system is built,
and again for each new batter recipe).

Draws long straight lines, measures bead width vs. time-since-start with the
camera and fits   w(t)/w_ss = 1 - exp(-(t - t_d)/tau)   for t > t_d,
giving the compliance time constant tau, dead time t_d and the steady-state
width ratio (= gain x nominal-height / real-height). The ratio seeds the
learner's flow bias; tau is the ILC's nominal lag. The fit can't tell t_d from
the lag (it reads 0.02-0.1 s on simulated pumps with 0.13-0.2 s), so the pump
lead uses the configured dead time instead.
"""
from __future__ import annotations

import copy

import numpy as np
from scipy.optimize import curve_fit

from ..config import MachineConfig
from ..geometry import Design, Layer, Stroke, arclength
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


def run_step_test(machine, cfg: MachineConfig, calib_path=None):
    """Draw the step test with learning off and without the pump lead (the fit needs the raw delay)."""
    from ..runner import Runner
    from .learner import Learner
    c = copy.deepcopy(cfg)
    c.extruder.start_lead = False
    return Runner(machine, c, Learner(path=None), calib_path).run(step_test_design(c), "off")


def steady_width_mm(strokes) -> float:
    """Mean width over the middle third of the step test's lines: where the calipers go. (Not the
    median: camera widths sit on pixel steps, so the median jumps by a third of a mm.)"""
    w = []
    for sm in strokes:
        s = arclength(sm.target_pts)
        w.append(sm.width_meas[sm.valid & (sm.width_meas > 0) & (s > s[-1] / 3) & (s < 2 * s[-1] / 3)])
    w = np.concatenate(w) if w else np.zeros(0)
    if len(w) < 20:
        raise ValueError("not enough valid width samples - is the camera seeing the lines?")
    return float(np.mean(w))
