"""Iterative learning control for batter drawing.

Three learners run trial-to-trial (one "trial" = one pancake):

1. Class-level basis-function ILC (generalises across designs of a class)
       m(s) = 1 + phi(s) . theta_c
       theta_c <- theta_c + gamma * dtheta,
       dtheta = argmin || e + Psi dtheta ||^2 + lam ||dtheta||^2
   with Psi = nominal-plant response to each feature (model-based learning
   filter) and e = relative width error measured by the camera.

2. Pointwise ILC for exact repeats (e.g. a cafe's logo printed every day)
       u_{k+1}(s) = Q[ u_k(s) - L * e_k(s + delta) ]
   delta = phase lead ~ v * tau (the flow lags the command), Q = zero-phase
   low-pass (Gaussian) for robustness.

3. Registration ILC: the XY offset between where we command and where batter
   lands, estimated from lateral errors along the stroke normals.

Fills (pancake base, icon fills) learn a single flow bias from
coverage-vs-spill because individual fill rings merge and can't be measured.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

from ..config import DATA_DIR
from . import features as F

STORE = DATA_DIR / "learned" / "params.json"
CLASSES = ("text", "shape", "logo", "freehand", "fill")
#                 bias  st_f  st_s  end_f end_s slow  dot
THETA_LO = np.array([-0.6, -1.0, -1.0, -1.5, -1.5, -2.0, -0.9])
THETA_HI = np.array([1.5, 4.0, 3.0, 1.0, 1.0, 2.0, 2.0])


@dataclass
class LearnerConfig:
    gamma: float = 0.7          # class-ILC step (0..1)
    lam: float = 0.02           # Tikhonov regularisation
    repeat_L: float = 0.6       # pointwise ILC gain
    repeat_q_sigma_mm: float = 2.5
    offset_gamma: float = 0.7
    fill_gamma: float = 1.2
    ds_line: float = 1.0
    ds_fill: float = 2.0


@dataclass
class Learner:
    path: Path = STORE
    cfg: LearnerConfig = field(default_factory=LearnerConfig)
    data: dict = field(default_factory=dict)
    nominal_tau_s: float = F.NOMINAL_TAU_S       # set from config (sysid) by the Runner
    nominal_dead_s: float = F.NOMINAL_DEAD_S

    def __post_init__(self):
        if not self.data:
            self.data = self._load()

    # ------------------------------------------------------------ storage
    def _empty(self):
        return {"classes": {c: {"theta": [0.0] * F.K, "trials": 0, "history": []} for c in CLASSES},
                "machine": {"offset_mm": [0.0, 0.0], "history": []},
                "repeat": {}}

    def _load(self):
        if self.path and Path(self.path).exists():
            d = json.loads(Path(self.path).read_text())
            base = self._empty()
            base["classes"].update(d.get("classes", {}))
            base["machine"].update(d.get("machine", {}))
            base["repeat"].update(d.get("repeat", {}))
            return base
        return self._empty()

    def save(self):
        if self.path:
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
            Path(self.path).write_text(json.dumps(self.data))

    def _record(self, meas, stamp: float):
        """One entry per finished pancake: the Results tiles (/api/learning trials) read these."""
        h = self.data["machine"]["history"]
        h.append({"t": stamp, "offset_meas": None if meas.offset_mm is None else np.round(meas.offset_mm, 3).tolist(),
                  "score": meas.score, "line_err_mm": meas.line_err_mm, "line_found": meas.line_found,
                  "width_err": meas.width_rel_rmse})
        self.data["machine"]["history"] = h[-300:]

    def reset(self, cls: str | None = None):
        if cls is None:
            self.data = self._empty()
        else:
            self.data["classes"][cls] = self._empty()["classes"][cls]
        self.save()

    # ------------------------------------------------------------ queries used by the planner
    def theta(self, cls: str) -> np.ndarray:
        c = self.data["classes"].get(cls) or self.data["classes"]["shape"]
        return np.asarray(c["theta"], float)

    def offset(self) -> np.ndarray:
        return np.asarray(self.data["machine"]["offset_mm"], float)

    def flow_profile(self, cls: str, role: str, pts: np.ndarray, v_nom: float, accel: float,
                     repeat_key: str | None = None) -> np.ndarray:
        if role == "fill":
            # Fill rings merge, so only their overall bias is measurable (coverage).
            # The start/end/slow-down terms are the same pressure physics as the
            # line classes, so transfer them from whichever classes have trained.
            phi, _, _ = F.features(pts, v_nom, accel)
            th = self.theta("fill").copy()
            trained = [self.theta(c) for c in CLASSES[:-1] if self.data["classes"][c]["trials"] > 0]
            if trained:
                th[1:6] = np.mean(trained, axis=0)[1:6]
            th[6] = 0.0
            m = 1.0 + phi @ th
        else:
            phi, _, _ = F.features(pts, v_nom, accel)
            m = 1.0 + phi @ self.theta(cls)
        if repeat_key and repeat_key in self.data["repeat"]:
            u = np.asarray(self.data["repeat"][repeat_key], float)
            if len(u) == len(m):
                m = m + u
        return np.clip(m, 0.05, 4.0)

    # ------------------------------------------------------------ learning updates
    def update_from_trial(self, job, meas, mode: str = "class", design_title: str = "", record: bool = True) -> dict:
        """job: planner.Job, meas: vision.metrics.TrialMeasurement.
        mode: "class" (generalising) | "repeat" (pointwise for this exact design) | "off".
        record: list the pancake in the Results history (False for a stopped job), whatever the mode."""
        report = {"mode": mode, "classes": {}}
        stamp = time.time()
        if mode == "off":
            if record:
                self._record(meas, stamp)
                self.save()
            return report
        by_cls: dict[str, list] = {}
        for sm in meas.strokes:
            if sm.role != "line" or sm.valid.sum() < 2:
                continue
            by_cls.setdefault(sm.cls, []).append(sm)

        if mode == "class":
            for cls, sms in by_cls.items():
                rows, errs = [], []
                for sm in sms:
                    phi, t, v = F.features(sm.cmd_pts, sm.speed, job.accel)
                    psi = F.lag_response(phi, t, v, self.nominal_tau_s, self.nominal_dead_s)
                    psi = F.smooth_along(psi, self.cfg.ds_line, sm.width * 0.5)
                    # the current flow multiplier scales the sensitivity
                    rows.append(psi[sm.valid])
                    errs.append(sm.rel_err[sm.valid])
                Psi = np.vstack(rows)
                e = np.concatenate(errs)
                active = np.abs(Psi).sum(0) > 1e-6
                dth = np.zeros(F.K)
                A = Psi[:, active]
                dth[active] = -np.linalg.solve(A.T @ A + self.cfg.lam * len(e) * np.eye(active.sum()), A.T @ e)
                th = self.theta(cls) + self.cfg.gamma * dth
                th = np.clip(th, THETA_LO, THETA_HI)
                self.data["classes"][cls]["theta"] = th.tolist()
                report["classes"][cls] = {"theta": th.round(3).tolist(), "n": int(len(e)),
                                          "rms_rel_err": float(np.sqrt(np.mean(e ** 2)))}

        elif mode == "repeat":
            for sm in meas.strokes:
                if sm.role != "line" or sm.valid.sum() < 2:
                    continue
                key = sm.repeat_key
                u = np.asarray(self.data["repeat"].get(key, np.zeros(len(sm.rel_err))), float)
                if len(u) != len(sm.rel_err):
                    u = np.zeros(len(sm.rel_err))
                e = np.where(sm.valid, sm.rel_err, 0.0)
                lead = int(round(sm.speed * self.nominal_tau_s / self.cfg.ds_line))
                e_lead = np.r_[e[lead:], np.full(min(lead, len(e)), e[-1] if len(e) else 0.0)][:len(e)]
                u_new = F.smooth_along(u - self.cfg.repeat_L * e_lead, self.cfg.ds_line, self.cfg.repeat_q_sigma_mm)
                self.data["repeat"][key] = np.clip(u_new, -0.8, 2.0).round(4).tolist()
            report["repeat_strokes"] = len(meas.strokes)

        # registration offset (shared by all classes)
        if meas.offset_mm is not None and np.all(np.isfinite(meas.offset_mm)):
            off = self.offset() + self.cfg.offset_gamma * np.asarray(meas.offset_mm)
            self.data["machine"]["offset_mm"] = off.round(3).tolist()
            report["offset_mm"] = off.round(3).tolist()

        # fill bias from coverage (holes -> more batter, spill -> less)
        if meas.fill_error is not None and mode == "class":
            th = self.theta("fill")
            th[0] = float(np.clip(th[0] - self.cfg.fill_gamma * meas.fill_error, THETA_LO[0], THETA_HI[0]))
            self.data["classes"]["fill"]["theta"] = th.tolist()
            report["classes"]["fill"] = {"theta": th.round(3).tolist(), "fill_error": meas.fill_error}

        # history for learning curves
        for cls in set(list(by_cls) + (["fill"] if meas.fill_error is not None else [])):
            c = self.data["classes"][cls]
            c["trials"] += 1
            c["history"].append({"t": stamp, "score": meas.score, "class_rms": meas.class_rms.get(cls),
                                 "iou": meas.detail_iou, "design": design_title, "mode": mode})
            c["history"] = c["history"][-300:]
        if record:
            self._record(meas, stamp)
        self.save()
        return report
