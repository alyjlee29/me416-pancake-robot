"""Iterative learning control for batter drawing.

Three learners run trial-to-trial (one "trial" = one pancake):

1. Class-level basis-function ILC (generalises across designs of a class)
       m(s) = 1 + phi(s) . theta_c,    theta_c = prior + theta_machine + delta_c
       z <- z + gamma * dz,  z = [theta_machine, delta_c...],
       dz = argmin || e + Psi dz ||^2 + lam (||dtheta_machine||^2 + delta_ridge ||ddelta||^2)
   with Psi = nominal-plant response to each feature (model-based learning
   filter) and e = relative width error measured by the camera. The pump is
   the same for every class, so most of it is learned once (theta_machine)
   and each class only keeps what differs (delta_c, held small). prior seeds
   the flow bias from the step test (sysid steady_width_ratio).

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


def warm_start_bias(cfg) -> float:
    """Flow bias that brings the step test's lines (extruder.steady_width_ratio, a true width) to target."""
    r = cfg.extruder.steady_width_ratio
    return float(np.clip(1.0 / r - 1.0, THETA_LO[0], THETA_HI[0])) if r > 0 else 0.0


@dataclass
class LearnerConfig:
    gamma: float = 0.7          # class-ILC step (0..1)
    lam: float = 0.02           # Tikhonov regularisation
    shared: bool = True         # one machine model + small class deltas (False: one theta per class)
    delta_ridge: float = 10.0   # how much harder the class deltas are held back than the machine model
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
    prior_bias: float = 0.0                      # flow bias before any learning (configure)

    def __post_init__(self):
        if not self.data:
            self.data = self._load()

    def configure(self, cfg) -> None:
        """Plant model and warm start from the machine config (the Runner calls this)."""
        self.nominal_tau_s = cfg.extruder.tau_s
        self.nominal_dead_s = max(cfg.extruder.dead_s - cfg.pump_lead_s(), 0.0)   # the lead cancels the dead time
        self.prior_bias = warm_start_bias(cfg)

    # ------------------------------------------------------------ storage
    def _empty(self):
        """classes[c].theta: the class's own part (for line classes, its delta from machine.theta when shared)."""
        return {"classes": {c: {"theta": [0.0] * F.K, "trials": 0, "history": []} for c in CLASSES},
                "machine": {"offset_mm": [0.0, 0.0], "theta": [0.0] * F.K, "history": []},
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
    def _prior(self) -> np.ndarray:
        b = np.zeros(F.K)
        b[0] = self.prior_bias
        return b

    def _base(self) -> np.ndarray:
        """What every line class starts from: the warm-start prior plus the machine model."""
        return self._prior() + (np.asarray(self.data["machine"]["theta"], float) if self.cfg.shared else 0.0)

    def theta(self, cls: str) -> np.ndarray:
        cls = cls if cls in self.data["classes"] else "shape"
        own = np.asarray(self.data["classes"][cls]["theta"], float)
        if cls == "fill":                   # fills learn their own bias from coverage
            return own
        return np.clip(self._base() + own, THETA_LO, THETA_HI)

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
    def _class_step(self, blocks: dict) -> None:
        """One regularised Newton step for the classes drawn in this pancake. blocks: cls -> (Psi, e).
        Unknowns: [machine theta (if shared), each class's own part]; a class's rows see both."""
        K, shared = F.K, self.cfg.shared
        if not blocks:
            return
        if not shared and len(blocks) > 1:                 # independent classes: one step each
            for cls, b in blocks.items():
                self._class_step({cls: b})
            return
        groups = (["machine"] if shared else []) + list(blocks)
        n = sum(len(e) for _, e in blocks.values())
        X, e = np.zeros((n, K * len(groups))), np.zeros(n)
        i = 0
        for cls, (psi, ec) in blocks.items():
            r = slice(i, i + len(ec))
            j = groups.index(cls)
            X[r, j * K:(j + 1) * K] = psi
            if shared:
                X[r, :K] = psi
            e[r] = ec
            i += len(ec)
        ridge = np.concatenate([np.full(K, self.cfg.delta_ridge if shared and g != "machine" else 1.0) for g in groups])
        active = np.abs(X).sum(0) > 1e-6
        dz = np.zeros(X.shape[1])
        A = X[:, active]
        dz[active] = -np.linalg.solve(A.T @ A + self.cfg.lam * n * np.diag(ridge[active]), A.T @ e)
        step = {g: self.cfg.gamma * dz[j * K:(j + 1) * K] for j, g in enumerate(groups)}
        # store each part so that the class's theta stays inside the limits (no wind-up at a limit)
        base = self._prior()
        if shared:
            m = np.asarray(self.data["machine"]["theta"], float) + step["machine"]
            m = np.clip(base + m, THETA_LO, THETA_HI) - base
            self.data["machine"]["theta"] = m.tolist()
            base = base + m
        for cls in blocks:
            own = np.asarray(self.data["classes"][cls]["theta"], float) + step[cls]
            self.data["classes"][cls]["theta"] = (np.clip(base + own, THETA_LO, THETA_HI) - base).tolist()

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
            blocks = {}
            for cls, sms in by_cls.items():
                rows, errs = [], []
                for sm in sms:
                    phi, t, v = F.features(sm.cmd_pts, sm.speed, job.accel)
                    psi = F.lag_response(phi, t, v, self.nominal_tau_s, self.nominal_dead_s)
                    psi = F.smooth_along(psi, self.cfg.ds_line, sm.width * 0.5)
                    # the current flow multiplier scales the sensitivity
                    rows.append(psi[sm.valid])
                    errs.append(sm.rel_err[sm.valid])
                blocks[cls] = (np.vstack(rows), np.concatenate(errs))
            self._class_step(blocks)
            for cls, (_, e) in blocks.items():
                report["classes"][cls] = {"theta": self.theta(cls).round(3).tolist(), "n": int(len(e)),
                                          "rms_rel_err": float(np.sqrt(np.mean(e ** 2)))}
            if self.cfg.shared:
                report["machine_theta"] = np.round(self.data["machine"]["theta"], 3).tolist()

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
