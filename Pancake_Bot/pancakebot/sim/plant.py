"""Physical plant model: batter dispenser dynamics + deposition, spreading
and browning in the pan.

Dispenser model (the batter carriage, docs/x_carriage/README.md): a peristaltic
pump on the carriage, fed by gravity from a bottle hanging behind the beam, pushes
batter straight down into a steel-tube nozzle fixed ~60 mm above the pan floor.
The pump displaces batter into a compliant store (pump tubing stretch, trapped
air) - stored volume V acts like pressure; batter leaves the nozzle at
Q = V / tau, and only while the (optional) shut-off valve is open (the carriage
has none). It then falls to the pan, which adds to the dead time. The rollers make
the flow pulse once per roller pass, so the ripple follows the rotor (pumped
volume), not the clock. Flow lags at stroke starts and keeps coming briefly
after the pump stops unless the pump sucks back.

The PlantTruth parameters are *hidden* from the learner (it only sees camera
images), which is what makes the simulation a fair test of the ILC.
"""
from __future__ import annotations

from dataclasses import dataclass, field

import cv2
import numpy as np


@dataclass
class PlantTruth:
    name: str = "rev_g5"
    tau_s: float = 0.3             # compliance time constant (pump tubing stretch, trapped air)
    dead_s: float = 0.13           # transport delay, including the fall from the nozzle to the pan
    gain: float = 0.9              # real displaced volume / commanded (peristaltic slip)
    settle_height_mm: float = 1.6  # how tall a bead stays (viscosity); nominal assumption is 1.5
    offset_mm: tuple = (1.2, -0.8) # camera/machine registration error
    scale: float = 1.003           # steps/mm calibration error
    pulsation: float = 0.0         # roller ripple: flow swings by +- this fraction once per roller pass
    pulse_mm3: float = 500.0       # batter pushed per roller pass
    flow_noise: float = 0.02       # random slow drift of flow
    valve_delay_s: float = 0.08    # shut-off valve actuation lag (servo pinch valve ~50-150 ms)
    seed: int = 0

    @classmethod
    def preset(cls, name: str, **kw) -> "PlantTruth":
        presets = {
            # The batter carriage. ESTIMATES until the pump is measured (scripts/sysid.py, and mL per
            # revolution into a cup): short outlet, so a short lag; 0.11 s to fall 60 mm plus ~0.02 s
            # in the pump; two rollers at ~5 mL/rev (final CAD: 5.42 in theory, real pumps ~85%), so one pulse per 2.5 mL.
            "rev_g5": dict(tau_s=0.3, dead_s=0.13, gain=0.9, pulsation=0.2, pulse_mm3=2500.0,
                           settle_height_mm=1.6),
            "ideal": dict(tau_s=0.02, dead_s=0.0, gain=1.0, pulsation=0.0, settle_height_mm=1.5,
                          offset_mm=(0.0, 0.0), scale=1.0, flow_noise=0.0),
        }
        if name not in presets:                 # e.g. the retired method1_pump_hose / method2_syringe
            raise ValueError(f"unknown plant preset {name!r}: use {' or '.join(presets)}")
        p = dict(presets[name])
        p.update(kw)
        return cls(name=name, **p)


def extruder_flow(t: np.ndarray, e: np.ndarray, truth: PlantTruth, mm3_per_unit: float,
                  state: dict | None = None, rng=None, valve: np.ndarray | None = None) -> np.ndarray:
    """Commanded extruder position -> batter volume flow out of the nozzle (mm^3/s).
    Model: displaced volume charges a compliant store V (pressure ~ V);
    nozzle outflow Q = V / tau when V > 0 (no outflow under suction)."""
    state = state if state is not None else {}
    rng = rng or np.random.default_rng(truth.seed)
    n = len(t)
    if n < 2:
        return np.zeros(n)
    dt = np.diff(t, prepend=t[0])
    de = np.diff(e, prepend=e[0])
    qin = np.where(dt > 0, de / np.maximum(dt, 1e-9), 0.0) * mm3_per_unit * truth.gain
    if truth.dead_s > 0:
        qin = np.interp(t - truth.dead_s, t, qin, left=0.0)
    if truth.pulsation > 0:
        # the ripple follows the rotor: one pulse per roller pass, i.e. per pulse_mm3 pumped
        rotor = state.get("rotor_mm3", 0.0) + np.cumsum(qin * dt)
        state["rotor_mm3"] = float(rotor[-1])
        qin = np.where(qin > 0, qin * (1 + truth.pulsation * np.sin(2 * np.pi * rotor / truth.pulse_mm3)), qin)
    if truth.flow_noise > 0:
        drift = np.cumsum(rng.normal(0, 1, n)) * np.sqrt(np.mean(dt) + 1e-12)
        drift = cv2.GaussianBlur(drift.reshape(1, -1), (0, 0), 50).ravel()
        qin = np.where(qin > 0, qin * (1 + truth.flow_noise * np.tanh(drift)), qin)
    if valve is None:
        is_open = np.ones(n, bool)
    else:
        is_open = np.interp(t - truth.valve_delay_s, t, valve.astype(float), left=float(valve[0])) > 0.5
    V = state.get("V", 0.0)
    q = np.zeros(n)
    tau = truth.tau_s
    for i in range(n):
        h = dt[i]
        V += qin[i] * h
        if V > 0 and h > 0 and is_open[i]:
            out = V * (1 - np.exp(-h / tau))
            V -= out
            q[i] = out / h
    state["V"] = V
    return q


@dataclass
class BatterSim:
    """Height-field batter model on the griddle (row index = y, col = x)."""
    workspace: tuple = (220.0, 220.0)
    ppm: float = 2.5
    margin: float = 10.0
    truth: PlantTruth = field(default_factory=PlantTruth)

    def __post_init__(self):
        self.origin = np.array([-self.margin, -self.margin])
        w = int((self.workspace[0] + 2 * self.margin) * self.ppm)
        h = int((self.workspace[1] + 2 * self.margin) * self.ppm)
        self.shape = (h, w)
        self.rng = np.random.default_rng(self.truth.seed)
        self.reset()

    def reset(self):
        self.height = np.zeros(self.shape, np.float32)       # settled batter (all layers)
        self.covered = np.zeros(self.shape, bool)
        self.t_first = np.full(self.shape, np.inf, np.float32)
        self.layer_masks: list[np.ndarray] = []
        self._dep = np.zeros(self.shape, np.float32)
        self._dep_t = np.zeros(self.shape, np.float32)
        self.ext_state = {"V": 0.0}
        self.clock = 0.0

    # ---------------------------------------------------------------- deposition
    def actual_xy(self, x, y):
        tr = self.truth
        return x * tr.scale + tr.offset_mm[0], y * tr.scale + tr.offset_mm[1]

    def deposit(self, t, x, y, q):
        """Splat volume q*dt at the (actual) nozzle positions."""
        dt = np.diff(t, prepend=t[0])
        vol = q * dt
        sel = vol > 1e-6
        if not sel.any():
            return
        ax, ay = self.actual_xy(x[sel], y[sel])
        u = (ax - self.origin[0]) * self.ppm
        v = (ay - self.origin[1]) * self.ppm
        vol = vol[sel]
        tt = t[sel]
        i0 = np.floor(u).astype(int)
        j0 = np.floor(v).astype(int)
        fu, fv = u - i0, v - j0
        h, w = self.shape
        px_area = 1.0 / self.ppm ** 2
        for di, dj, wt in ((0, 0, (1 - fu) * (1 - fv)), (1, 0, fu * (1 - fv)), (0, 1, (1 - fu) * fv), (1, 1, fu * fv)):
            ii, jj = i0 + di, j0 + dj
            ok = (ii >= 0) & (ii < w) & (jj >= 0) & (jj < h)
            np.add.at(self._dep, (jj[ok], ii[ok]), (vol * wt)[ok] / px_area)
            np.add.at(self._dep_t, (jj[ok], ii[ok]), (vol * wt * tt)[ok] / px_area)

    def run_trajectory(self, traj: dict, mm3_per_unit: float):
        q = extruder_flow(traj["t"], traj["e"], self.truth, mm3_per_unit, self.ext_state, self.rng,
                          traj.get("valve"))
        self.deposit(traj["t"], traj["x"], traj["y"], q)
        self.clock = float(traj["t"][-1])
        return q

    # ---------------------------------------------------------------- spreading
    def settle(self, max_iter: int = 2500) -> np.ndarray:
        """Spread the freshly deposited batter until it is no taller than the
        settle height (volume-conserving 'sandpile' relaxation), merge it into
        the griddle state and return the new layer's coverage mask."""
        H = self._dep.copy()
        h0 = self.truth.settle_height_mm
        k = np.array([[1, 2, 1], [2, 0, 2], [1, 2, 1]], np.float32) / 12.0
        for _ in range(max_iter):
            ex = np.maximum(H - h0, 0)
            if ex.max() < 0.02 * h0:
                break
            H -= ex
            H += cv2.filter2D(ex, -1, k, borderType=cv2.BORDER_CONSTANT)
        new = H > 0.3 * h0
        # NB: even-sized kernels shift masks by a pixel (off-centre anchor) - keep kernels odd
        new = cv2.morphologyEx(new.astype(np.uint8), cv2.MORPH_CLOSE, cv2.getStructuringElement(cv2.MORPH_CROSS, (3, 3))) > 0
        # time each new pixel got batter: time of the nearest deposit pixel
        dep_px = self._dep > 1e-4
        fresh = new & ~self.covered
        if dep_px.any() and fresh.any():
            tmap = np.where(dep_px, self._dep_t / np.maximum(self._dep, 1e-9), 0).astype(np.float32)
            src = (~dep_px).astype(np.uint8)
            _, labels = cv2.distanceTransformWithLabels(src, cv2.DIST_L2, 5, labelType=cv2.DIST_LABEL_PIXEL)
            lut = np.zeros(labels.max() + 1, np.float32)
            lut[labels[dep_px]] = tmap[dep_px]
            self.t_first[fresh] = lut[labels[fresh]]
        self.height += H
        self.covered |= new
        self.layer_masks.append(new)
        self._dep[:] = 0
        self._dep_t[:] = 0
        return new

    # ---------------------------------------------------------------- appearance
    def top_colors(self, now: float) -> tuple[np.ndarray, np.ndarray]:
        """BGR colour + alpha of the batter as seen from above."""
        age = np.where(self.covered, now - self.t_first, 0)
        alpha = cv2.GaussianBlur(self.covered.astype(np.float32), (0, 0), 0.6)
        base = np.array([150, 214, 236], np.float32)             # raw batter (BGR)
        set_ = np.array([120, 190, 225], np.float32)             # setting / drier top
        k = np.clip(age / 90.0, 0, 1)[..., None]
        col = base * (1 - k) + set_ * k
        tex = self.rng.normal(0, 4, self.shape).astype(np.float32)[..., None]
        col = col + tex
        # bubbles appear on the top surface as it cooks
        bub = (self.rng.random(self.shape) < 0.002 * np.clip(age / 60, 0, 1)) & self.covered
        col[bub] *= 0.75
        return np.clip(col, 0, 255), alpha

    def bottom_colors(self, flip_time: float) -> np.ndarray:
        """Underside after cooking until flip_time (what the customer sees)."""
        cook = np.where(self.covered, flip_time - self.t_first, 0)
        b = 1 - np.exp(-np.clip(cook, 0, None) / 95.0)
        pale = np.array([150, 214, 240], np.float32)
        gold = np.array([60, 150, 215], np.float32)
        dark = np.array([25, 60, 110], np.float32)
        b3 = b[..., None]
        col = np.where(b3 < 0.5, pale + (gold - pale) * (b3 / 0.5), gold + (dark - gold) * ((b3 - 0.5) / 0.5))
        col = col + self.rng.normal(0, 3, self.shape).astype(np.float32)[..., None]
        return np.clip(col, 0, 255)
