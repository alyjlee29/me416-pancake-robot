"""Job -> G-code for GRBL on the robot's Arduino Mega (dispenser on the Z
axis; a 4-axis GRBL-protocol board could put it on A, freeing Z for a nozzle
lift) or Marlin (E axis).

Absolute positioning for everything; dispenser position is tracked here and
reset to 0 at the top of every layer program (G92). Each layer is a separate
program so the job runner can stop, park, photograph and dwell between them.
The batter carriage has no Z unit: the nozzle is fixed `z.draw_mm` (~60 mm) above the pan
floor, high enough to pass over fresh batter and the pan wall, so the nozzle
is never moved (any Z words drive the pump). With a Z unit (`z.enabled`) the
nozzle drops to `z.draw_mm` to dispense and lifts to `z.travel_mm` for every
travel move, and moves to and from park (outside the pan) go at `z.clear_mm`,
over the pan wall.
"""
from __future__ import annotations

import re

import numpy as np

from .config import MachineConfig
from .geometry import turn_angles
from .learning import features as F
from .planner import Job, PlannedStroke


PAN_WALL_CLEARANCE_MM = 5.0     # a fixed nozzle must pass at least this far over the pan wall


class WorkspaceError(ValueError):
    pass


def _comment(s: str) -> str:
    """Text that is safe inside a G-code comment: no line breaks (they would start new,
    executable lines) and none of GRBL's real-time characters (! ~ ? act even in comments)."""
    return re.sub(r"[^A-Za-z0-9 _.,:#&+/'-]", "", str(s))[:60]


def _compress(pts, flow, max_seg=8.0, ang_tol=np.radians(1.5), flow_tol=0.015):
    """Drop samples that add nothing (collinear, same flow) to keep the
    firmware's planner fed with fewer, longer segments."""
    if len(pts) <= 2:
        return np.arange(len(pts))
    keep = [0]
    ang = turn_angles(pts)
    acc = 0.0
    for i in range(1, len(pts) - 1):
        acc += np.linalg.norm(pts[i] - pts[i - 1])
        if ang[i] > ang_tol or abs(flow[i] - flow[keep[-1]]) > flow_tol or acc >= max_seg:
            keep.append(i)
            acc = 0.0
    keep.append(len(pts) - 1)
    return np.asarray(keep)


class GcodeWriter:
    def __init__(self, cfg: MachineConfig):
        self.cfg = cfg
        self.ax = cfg.gcode.extruder_axis if cfg.gcode.dialect == "grbl" else "E"
        if cfg.z.enabled and self.ax == "Z":
            raise ValueError("Z is the nozzle lift, so the pump needs another axis: A on a 4-axis GRBL-protocol "
                             "board or E on Marlin. The robot's 3-axis GRBL has no axis to spare")
        self.e = 0.0
        self.lines: list[str] = []

    def z_to(self, z: float):
        if self.cfg.z.enabled:
            self.emit(f"G1 Z{z:.3f} F{self.cfg.z.speed_mm_s * 60:.0f}")

    def emit(self, s: str):
        self.lines.append(s)

    def e_move(self, d_units: float, mm3_s: float | None = None):
        """Pump-only move, at the suck-back speed unless mm3_s is given."""
        if abs(d_units) < 1e-7:
            return
        ext = self.cfg.extruder
        self.e += d_units
        f = (mm3_s or ext.retract_speed_mm3_s) / ext.mm3_per_unit * 60.0
        self.emit(f"G1 {self.ax}{self.e:.5f} F{f:.3f}")

    def e_to(self, e_abs: float, seconds: float):
        """Pump-only move to e_abs that takes `seconds`."""
        d = e_abs - self.e
        if abs(d) < 1e-7 or seconds <= 0:
            return
        self.e = e_abs
        self.emit(f"G1 {self.ax}{self.e:.5f} F{abs(d) / seconds * 60.0:.3f}")

    def header(self, layer_idx: int, shade: str):
        self.emit(f"; layer {layer_idx} shade={shade}")
        self.emit("G21")
        self.emit("G90")
        if self.cfg.gcode.dialect == "marlin":
            self.emit("M82")
        self.emit(f"G92 {self.ax}0")
        self.e = 0.0
        self.z_to(self.cfg.z.clear_mm)       # the head starts at park, outside the pan wall

    def stroke(self, ps: PlannedStroke):
        cfg, ext = self.cfg, self.cfg.extruder
        p = ps.cmd
        # Last line of defence before metal moves: never command the nozzle off the gantry.
        W, H = cfg.workspace_mm
        if not (np.all(np.isfinite(p)) and p[:, 0].min() >= 0 and p[:, 0].max() <= W
                and p[:, 1].min() >= 0 and p[:, 1].max() <= H):
            raise WorkspaceError(f"a stroke falls outside the {W:.0f} x {H:.0f} mm workspace - "
                                 f"make the pancake smaller or move the pan towards the centre")
        self.emit(f"; stroke {ps.order} cls={ps.cls} role={ps.role} src={ps.src_index}")
        self.emit(f"G0 X{p[0, 0]:.3f} Y{p[0, 1]:.3f} F{cfg.travel_speed_mm_s * 60:.0f}")
        self.z_to(cfg.z.draw_mm)
        valve = bool(cfg.gcode.valve_open)
        # extruder.stream_fraction: the pump turns at a fixed rate (mm3/s), whatever the line needs
        stream = ext.stream_fraction * cfg.pump_top_mm3_s()
        flow = np.ones_like(ps.flow) if stream else ps.flow
        vol_per_mm = stream / ps.speed if stream else ps.width * cfg.bead_height_mm
        # Without a valve: push back what the last stroke sucked out, plus the volume
        # the compliant pump tubing stores at this stroke's flow (tau x Q), so flow starts at once.
        relief = 0.0
        if not valve and ext.pressure_relief:
            relief = ext.tau_s * vol_per_mm * ps.speed
        lead = cfg.pump_lead_s()
        if lead > 0:
            self._stroke_with_lead(ps, flow, vol_per_mm, relief, lead, stream)
            self.z_to(cfg.z.travel_mm)
            return
        if valve:
            self.emit(cfg.gcode.valve_open)       # tubing stays pressurised behind a closed valve
        else:
            self.e_move((ext.retract_mm3 + ext.prime_mm3 + relief) / ext.mm3_per_unit, stream)
        idx = _compress(p, flow)
        f = ps.speed * 60.0
        for a, b in zip(idx[:-1], idx[1:]):
            seg = np.linalg.norm(np.diff(p[a:b + 1], axis=0), axis=1)
            fl = 0.5 * (flow[a:b] + flow[a + 1:b + 1])
            vol = float(np.sum(seg * fl)) * vol_per_mm
            self.e += vol / ext.mm3_per_unit
            self.emit(f"G1 X{p[b, 0]:.3f} Y{p[b, 1]:.3f} {self.ax}{self.e:.5f} F{f:.0f}")
        if valve:
            self.emit(cfg.gcode.valve_close)
        else:
            self.e_move(-(ext.retract_mm3 + relief) / ext.mm3_per_unit, stream)
        self.z_to(cfg.z.travel_mm)

    def _stroke_with_lead(self, ps: PlannedStroke, flow: np.ndarray, vol_per_mm: float, relief: float,
                          lead: float, stream: float):
        """The pump moves of a stroke (push, flow, suck back), all `lead` s earlier: the batter takes that
        long to reach the pan, so it lands under the nozzle. The nozzle waits at the start while the pump
        gets ahead, and the suck-back starts before the nozzle reaches the end. Same volume as without.
        stream: the pump's fixed rate (mm3/s) for the push and suck-back too; 0 = the suck-back speed."""
        cfg, ext = self.cfg, self.cfg.extruder
        p, mpu = ps.cmd, ext.mm3_per_unit
        back = (ext.retract_mm3 + relief) / mpu
        _, t, _ = F.features(p, ps.speed, cfg.accel_mm_s2)          # when the nozzle passes each sample
        seg = np.linalg.norm(np.diff(p, axis=0), axis=1)
        per_mm = vol_per_mm / mpu                                   # units per mm at flow 1
        flow_e = np.r_[0, np.cumsum(seg * 0.5 * (flow[1:] + flow[:-1]))] * per_mm
        # pump position after the push vs time, without the lead: the flow, then the suck-back
        T = t[-1]
        kt = np.r_[t, T + max(back / ((stream or ext.retract_speed_mm3_s) / mpu), 1e-6)]
        ke = np.r_[flow_e, flow_e[-1] - back]
        self.e_move((ext.retract_mm3 + ext.prime_mm3 + relief) / mpu, stream)
        e0 = self.e
        prev = 0.0
        for k in ([T] if T < lead else []) + [lead]:                # nozzle waits, pump gets ahead
            self.e_to(e0 + np.interp(k, kt, ke), k - prev)
            prev = k
        e = e0 + np.interp(t + lead, kt, ke)                        # nozzle moves, pump stays ahead
        rate = np.diff(e) / np.maximum(seg, 1e-9) / per_mm
        f = ps.speed * 60.0
        for b in _compress(p, np.r_[rate, rate[-1]])[1:]:
            self.e = float(e[b])
            self.emit(f"G1 X{p[b, 0]:.3f} Y{p[b, 1]:.3f} {self.ax}{self.e:.5f} F{f:.0f}")
        self.e_move(e0 + ke[-1] - self.e, stream)                   # rest of the suck-back

    def park(self):
        cfg = self.cfg
        x, y = cfg.park_mm
        # Park (and home) are outside the pan. A fixed nozzle must already be over the pan wall.
        if not cfg.z.enabled and cfg.z.draw_mm < cfg.pan.wall_height_mm + PAN_WALL_CLEARANCE_MM:
            raise WorkspaceError(f"the nozzle is fixed {cfg.z.draw_mm:g} mm above the pan floor, so it can't "
                                 f"cross the {cfg.pan.wall_height_mm:g} mm pan wall to park: raise the robot "
                                 f"(z.draw_mm) or use a shallower pan")
        self.z_to(cfg.z.clear_mm)
        self.emit(f"G0 X{x:.3f} Y{y:.3f} F{self.cfg.travel_speed_mm_s * 60:.0f}")

    def dwell(self, seconds: float):
        if seconds <= 0:
            return
        if self.cfg.gcode.dialect == "grbl":
            self.emit(f"G4 P{seconds:.2f}")
        else:
            self.emit(f"G4 S{seconds:.2f}")


def park_program(cfg: MachineConfig) -> list[str]:
    """Just the move to park, where every photo is taken."""
    w = GcodeWriter(cfg)
    w.emit("G21")
    w.emit("G90")
    w.park()
    return w.lines


def layer_program(job: Job, layer_idx: int, cfg: MachineConfig) -> list[str]:
    w = GcodeWriter(cfg)
    w.header(layer_idx, job.shades[layer_idx])
    for ps in job.layers[layer_idx]:
        w.stroke(ps)
    w.park()
    return w.lines


def full_program(job: Job, cfg: MachineConfig) -> list[str]:
    """Whole pancake in one file (for running without the camera loop)."""
    lines = [f"; pancakebot job {job.key} '{_comment(job.design.title)}'", f"; stats {job.stats}",
             cfg.gcode.home_cmd]
    for li in range(len(job.layers)):
        lines += layer_program(job, li, cfg)
        w = GcodeWriter(cfg)
        w.dwell(job.dwell_s[li])
        lines += w.lines
    return lines
