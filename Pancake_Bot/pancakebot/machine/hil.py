"""Hardware-in-the-loop: the REAL motion controller (the MKS Gen L + grbl-Mega-5X, stepper
drivers, steppers - or FakeGrbl for desk testing) executes the G-code; we
sample its reported position at ~20 Hz and feed that measured trajectory into
the simulated extruder/batter/camera.

What this catches before batter is ever loaded: firmware config ($ settings,
steps/mm, accel, axis directions), serial streaming/buffering, real
junction/accel timing, homing, and the whole vision + learning loop running
on the real machine's motion.
"""
from __future__ import annotations

import threading
import time

import numpy as np

from ..config import MachineConfig
from ..sim.camera import SimCamera
from ..sim.plant import BatterSim, PlantTruth
from .serial_machine import SerialMachine


class HILMachine(SerialMachine):
    kind = "hil"

    def __init__(self, cfg: MachineConfig, port: str, truth: PlantTruth | None = None,
                 poll_hz: float = 20.0, time_scale: float = 1.0, seed: int = 0, **serial_kw):
        super().__init__(cfg, port=port, **serial_kw)
        self.truth = truth or PlantTruth.preset("rev_g5", seed=seed)
        self.batter = BatterSim(cfg.workspace_mm, truth=self.truth)
        self.camera = SimCamera(cfg, pan_center_mm=np.asarray(cfg.pancake_center_mm) + (9.0, -7.0), seed=seed)
        self.poll_hz = poll_hz
        self.time_scale = time_scale        # >1 when the controller runs sped up (FakeGrbl)
        self._samples: list[tuple] = []
        self._lock = threading.Lock()
        self._poll = False
        self._t0 = time.time()
        self.status_cb = self._on_status
        self.motion_log: list[dict] = []         # as SimMachine (nozzle height not logged: XY + pump only)

    def _on_status(self, t, state, wpos, mpos):
        # XY in work coordinates (what the G-code targets); pump in MACHINE
        # coordinates = physical rotor position, which never jumps on G92.
        if self._poll:
            with self._lock:
                self._samples.append((t, wpos[0], wpos[1], mpos[2]))

    def _poll_loop(self):
        while self._poll:
            try:
                self.realtime(b"?")
            except Exception:
                break
            # sample at poll_hz of *machine* time (a sped-up emulator needs faster polling)
            time.sleep(1.0 / min(self.poll_hz * self.time_scale, 250.0))

    def new_pancake(self):
        super().new_pancake()
        self.batter.reset()
        self.motion_log = []

    def run_program(self, lines, progress=None):
        if self.stopped:
            return
        self.ensure_homed()              # before sampling: the homing moves are not part of the drawing
        with self._lock:
            self._samples = []
        self._poll = True
        th = threading.Thread(target=self._poll_loop, daemon=True)
        th.start()
        try:
            super().run_program(lines, progress)
            time.sleep(2.0 / self.poll_hz)
        finally:
            self._poll = False
            th.join(timeout=1)
        with self._lock:
            s = np.array(self._samples, float)
        if len(s) < 2:
            return
        # wall-clock -> process time (undo an emulator's speed-up), resample to 100 Hz
        self.time_scale = getattr(self, "emulator_speedup", self.time_scale)
        t = (s[:, 0] - s[0, 0]) * self.time_scale
        if self.cfg.gcode.dialect == "marlin":       # GRBL MPos never jumps; Marlin's logical E does
            s[:, 3] = unwrap_extruder(t, s[:, 3], self.cfg)
        tt = np.arange(0, t[-1], 0.01)
        traj = {"t": self.batter.clock + tt,
                "x": np.interp(tt, t, s[:, 1]), "y": np.interp(tt, t, s[:, 2]), "e": np.interp(tt, t, s[:, 3])}
        q = self.batter.run_trajectory(traj, self.cfg.extruder.mm3_per_unit)
        self.batter.settle()
        self.last_traj = traj
        self.motion_log.append({"traj": traj, "q": q})

    def wait(self, seconds):
        self.batter.clock += seconds
        time.sleep(seconds / max(self.time_scale, 1e-6))

    def clock(self):
        return self.batter.clock

    def capture(self):
        return self.camera.render(self.batter, self.batter.clock)

    def served_preview(self, job):
        return self.camera.render_served(self.batter, self.batter.clock + 60.0, job.design.center_mm,
                                         job.design.diameter_mm)

    def status(self):
        d = super().status()
        d["kind"] = self.kind
        d["samples_last_layer"] = len(self._samples)
        return d


def unwrap_extruder(t: np.ndarray, e: np.ndarray, cfg: MachineConfig) -> np.ndarray:
    """Remove coordinate resets (e.g. Marlin's logical E after G92 E0) from a
    sampled extruder position: a jump faster than the extruder can physically
    move is a re-zero, not motion."""
    ext = cfg.extruder
    vmax = 3.0 * max(ext.retract_speed_mm3_s, cfg.mm3_per_mm("fill") * cfg.travel_speed_mm_s) / ext.mm3_per_unit
    de = np.diff(e)
    # reports can arrive in bursts with ~equal timestamps; use the typical spacing
    dt = np.maximum(np.diff(t), np.median(np.diff(t)) if len(t) > 2 else 1e-3)
    jump = np.abs(de) > vmax * dt + 1e-4
    de[jump] = 0.0
    return np.r_[e[0], e[0] + np.cumsum(de)]
