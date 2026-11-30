"""Geometry -> features used by the class-level (basis-function) ILC.

Flow multiplier along a stroke:   m(s) = 1 + phi(s) . theta_class
Features are computed from the stroke geometry + predicted motion, so a theta
learned on some designs transfers to *new* designs of the same class.
"""
from __future__ import annotations

import numpy as np
from scipy.ndimage import gaussian_filter1d

from ..geometry import arclength, turn_angles

FEATURES = ("bias", "start_fast", "start_slow", "end_fast", "end_slow", "slowdown", "dot")
K = len(FEATURES)

# Nominal plant model used for the ILC "learning filter". It does NOT have to be
# exact - ILC converges with model mismatch; better models converge faster.
NOMINAL_TAU_S = 0.4
FAST_TAU_S = 0.3          # two time scales per transient: lets the class model
SLOW_TAU_S = 1.0          # fit plants whose real lag differs from the nominal one
NOMINAL_DEAD_S = 0.05
JUNCTION_DEV_MM = 0.05
DOT_LEN_MM = 6.0


def predict_speed(pts: np.ndarray, v_nom: float, accel: float, closed: bool = False) -> np.ndarray:
    """Speed profile a GRBL/Marlin-style planner would produce on this polyline
    (junction-deviation corner limits + accel limits, stop at both ends)."""
    n = len(pts)
    if n < 2:
        return np.full(n, v_nom)
    ang = turn_angles(pts)
    c = np.cos(ang / 2)
    with np.errstate(divide="ignore", invalid="ignore"):
        vj = np.sqrt(np.where(c < 0.9999, accel * JUNCTION_DEV_MM * c / np.maximum(1 - c, 1e-9), np.inf))
    v = np.minimum(v_nom, vj)
    v[0] = v[-1] = 0.0
    ds = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    for i in range(1, n):                      # forward (accel) pass
        v[i] = min(v[i], np.sqrt(v[i - 1] ** 2 + 2 * accel * ds[i - 1]))
    for i in range(n - 2, -1, -1):             # backward (decel) pass
        v[i] = min(v[i], np.sqrt(v[i + 1] ** 2 + 2 * accel * ds[i]))
    return np.maximum(v, 0.3)


def times_along(pts: np.ndarray, v: np.ndarray) -> np.ndarray:
    ds = np.linalg.norm(np.diff(pts, axis=0), axis=1)
    vm = 0.5 * (v[1:] + v[:-1])
    return np.r_[0, np.cumsum(ds / np.maximum(vm, 0.3))]


def features(pts: np.ndarray, v_nom: float, accel: float, closed=False) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Returns (Phi [N,K], t [N], v [N])."""
    v = predict_speed(pts, v_nom, accel, closed)
    t = times_along(pts, v)
    T = t[-1] if len(t) else 0.0
    L = arclength(pts)[-1] if len(pts) > 1 else 0.0
    phi = np.zeros((len(pts), K))
    phi[:, 0] = 1.0
    phi[:, 1] = np.exp(-t / FAST_TAU_S)
    phi[:, 2] = np.exp(-t / SLOW_TAU_S)
    phi[:, 3] = np.exp(-(T - t) / FAST_TAU_S)
    phi[:, 4] = np.exp(-(T - t) / SLOW_TAU_S)
    phi[:, 5] = 1.0 - v / v_nom
    phi[:, 6] = 1.0 if L < DOT_LEN_MM else 0.0
    return phi, t, v


def lag_response(u: np.ndarray, t: np.ndarray, v: np.ndarray, tau=NOMINAL_TAU_S, dead=NOMINAL_DEAD_S) -> np.ndarray:
    """Nominal-model width response to a flow-multiplier perturbation u(s):
    Q_in = u*v  ->  first-order lag + dead time  ->  width ~ Q_out / v.
    Works column-wise if u is 2-D."""
    u2 = u.reshape(len(t), -1).astype(float)
    qin = u2 * v[:, None]
    # dead time: shift the input in time
    if dead > 0 and len(t) > 1:
        qin = np.vstack([np.interp(t - dead, t, qin[:, j], left=0.0) for j in range(qin.shape[1])]).T
    out = np.zeros_like(qin)
    state = np.zeros(qin.shape[1])
    for i in range(len(t)):
        dt = t[i] - t[i - 1] if i else 0.0
        a = 1 - np.exp(-dt / tau)
        state = state + a * (qin[i] - state)
        out[i] = state
    resp = out / np.maximum(v, 0.3)[:, None]
    return resp if u.ndim > 1 else resp[:, 0]


def smooth_along(x: np.ndarray, ds: float, sigma_mm: float) -> np.ndarray:
    if len(x) < 3 or sigma_mm <= 0:
        return x
    return gaussian_filter1d(x, sigma_mm / ds, axis=0, mode="nearest")
