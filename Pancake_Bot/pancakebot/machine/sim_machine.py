from __future__ import annotations

import numpy as np

from ..config import MachineConfig
from ..sim.camera import SimCamera
from ..sim.motion import GcodeParser, trajectory
from ..sim.plant import BatterSim, PlantTruth
from .base import Machine


class SimMachine(Machine):
    kind = "sim"

    def __init__(self, cfg: MachineConfig, truth: PlantTruth | None = None, seed: int = 0,
                 pan_offset_mm=(9.0, -7.0)):
        """pan_offset_mm: where the user actually put the pan relative to the nominal
        centre (nobody centres a pan perfectly on a frame with no base)."""
        self.cfg = cfg
        self.truth = truth or PlantTruth.preset("pump_hose", seed=seed)
        self.batter = BatterSim(cfg.workspace_mm, truth=self.truth)
        self.camera = SimCamera(cfg, pan_center_mm=np.asarray(cfg.pancake_center_mm) + pan_offset_mm, seed=seed)
        self.parser = GcodeParser(cfg)
        self.parser.pos[:2] = cfg.park_mm
        self.last_traj = None
        # Every program run since the last new_pancake(): its trajectory and the batter flow
        # that actually left the nozzle. The HMI replays this on the 3D model of the machine.
        self.motion_log: list[dict] = []
        self._stopped = False

    def new_pancake(self):
        self.batter.reset()
        self.parser.pos[:2] = self.cfg.park_mm
        self.motion_log = []
        self._stopped = False

    def run_program(self, lines, progress=None):
        if self._stopped:
            return
        moves = self.parser.parse(lines)
        if not moves:
            return
        traj = trajectory(moves, self.cfg.accel_mm_s2, t0=self.batter.clock)
        q = self.batter.run_trajectory(traj, self.cfg.extruder.mm3_per_unit)
        self.batter.settle()
        self.last_traj = traj
        self.motion_log.append({"traj": traj, "q": q})
        if progress:
            progress({"t": float(traj["t"][-1])})

    def wait(self, seconds):
        self.batter.clock += max(0.0, seconds)

    def clock(self):
        return self.batter.clock

    def capture(self):
        return self.camera.render(self.batter, self.batter.clock)

    def stop(self):
        self._stopped = True

    def status(self):
        return {"kind": self.kind, "plant": self.truth.name, "sim_time_s": round(self.batter.clock, 1),
                "pos": np.round(self.parser.pos[:2], 1).tolist()}

    def served_preview(self, job):
        return self.camera.render_served(self.batter, self.batter.clock + 60.0, job.design.center_mm,
                                         job.design.diameter_mm)
