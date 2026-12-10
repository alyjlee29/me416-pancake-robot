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
        self.truth = truth or PlantTruth.preset("rev_g5", seed=seed)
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

    def to_photo_spot(self):
        self.parser.pos[:2] = self.cfg.park_mm          # the simulated gantry is never out of place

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


def true_lines(machine, job):
    """Line widths measured on the simulated batter itself, not through the camera: the simulator's
    calipers. For a machine with a simulated batter (SimMachine, HILMachine), after the job has run."""
    import dataclasses

    from ..design.raster import RasterFrame
    from ..vision.metrics import measure_lines
    b, tr = machine.batter, machine.truth
    fr = RasterFrame(np.asarray(b.origin, float), b.ppm, b.shape)
    off = np.asarray(tr.offset_mm, float)
    sms = []
    for li, layer in enumerate(job.layers):           # along the path the nozzle really took
        lines = [dataclasses.replace(ps, target=ps.cmd * tr.scale + off) for ps in layer if ps.role == "line"]
        if lines and li < len(b.layer_masks):
            sms += measure_lines(b.layer_masks[li].astype(np.uint8), fr, lines)
    return sms
