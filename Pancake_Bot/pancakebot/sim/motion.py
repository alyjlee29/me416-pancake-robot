"""G-code -> time-sampled nozzle trajectory (x, y, e).

A small GRBL/Marlin-like motion planner: junction-deviation corner speeds,
trapezoidal accel/decel, coordinated extruder axis. The simulator consumes the
exact same G-code we send to the real controller.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

import numpy as np

from ..config import MachineConfig

WORD = re.compile(r"([A-Z])\s*(-?\d*\.?\d+)")

# Corner speed model, in mm. The MKS board's GRBL gets the same value ($11, machine/grbl.py),
# so the robot corners the way the simulator plans.
JUNCTION_DEVIATION_MM = 0.05


@dataclass
class Move:
    kind: str                  # "xy" | "e" | "dwell"
    p0: np.ndarray             # (x, y, e)
    p1: np.ndarray
    feed: float                # mm/s (xy) or units/s (e)
    duration: float = 0.0      # dwell
    valve: bool = True         # nozzle shut-off valve open during this move (True if there is no valve)
    z0: float | None = None    # nozzle height at the start / end of the move (a Z lift is a "dwell"
    z1: float | None = None    # that only changes z); only used to animate the machine


class GcodeParser:
    def __init__(self, cfg: MachineConfig):
        self.cfg = cfg
        self.ax = cfg.gcode.extruder_axis if cfg.gcode.dialect == "grbl" else "E"
        self.pos = np.zeros(3)          # x, y, dispenser
        # nozzle height (only costs time in the sim); the head starts parked, lifted over the pan wall.
        # Without a Z unit the nozzle is fixed at its drawing height.
        self.z = cfg.z.clear_mm if cfg.z.enabled else cfg.z.draw_mm
        self.feed = cfg.draw_speed_mm_s
        self.rel_e = False
        g = cfg.gcode
        self.valve_cmds = (g.valve_open.strip().upper(), g.valve_close.strip().upper())
        self.valve = not g.valve_open            # no valve configured -> nozzle always open

    def parse(self, lines) -> list[Move]:
        moves = []
        for raw in lines:
            line = raw.split(";")[0].strip().upper()
            if not line:
                continue
            if self.valve_cmds[0] and line == self.valve_cmds[0]:
                self.valve = True
                continue
            if self.valve_cmds[1] and line == self.valve_cmds[1]:
                self.valve = False
                continue
            n_before = len(moves)
            if line.startswith("$H") or line.startswith("G28"):
                tgt = np.array([0.0, 0.0, self.pos[2]])
                moves.append(Move("xy", self.pos.copy(), tgt, self.cfg.travel_speed_mm_s, z0=self.z, z1=self.z))
                self.pos = tgt
                continue
            words = dict((k, float(v)) for k, v in WORD.findall(line))
            g = words.get("G")
            m = words.get("M")
            if m == 83:
                self.rel_e = True
            elif m == 82:
                self.rel_e = False
            if g in (0, 1):
                tgt = self.pos.copy()
                if "X" in words:
                    tgt[0] = words["X"]
                if "Y" in words:
                    tgt[1] = words["Y"]
                if self.ax in words:
                    tgt[2] = self.pos[2] + words[self.ax] if self.rel_e else words[self.ax]
                if "F" in words:
                    self.feed = words["F"] / 60.0
                feed = self.cfg.travel_speed_mm_s if g == 0 else self.feed
                if "Z" in words and self.ax != "Z" and abs(words["Z"] - self.z) > 1e-9:
                    zf = self.cfg.z.speed_mm_s if g == 0 else self.feed
                    moves.append(Move("dwell", self.pos.copy(), self.pos.copy(), 0.0,
                                      abs(words["Z"] - self.z) / max(zf, 1e-6), z0=self.z, z1=words["Z"]))
                    self.z = words["Z"]
                if np.linalg.norm(tgt[:2] - self.pos[:2]) > 1e-9:
                    moves.append(Move("xy", self.pos.copy(), tgt, feed))
                elif abs(tgt[2] - self.pos[2]) > 1e-12:
                    moves.append(Move("e", self.pos.copy(), tgt, feed))
                self.pos = tgt
            elif g == 4:
                if self.cfg.gcode.dialect == "grbl":
                    sec = words.get("P", 0.0)
                else:
                    sec = words.get("S", words.get("P", 0.0) / 1000.0)
                moves.append(Move("dwell", self.pos.copy(), self.pos.copy(), 0.0, sec))
            elif g == 92:
                if self.ax in words:
                    self.pos[2] = words[self.ax]
                if "X" in words:
                    self.pos[0] = words["X"]
                if "Y" in words:
                    self.pos[1] = words["Y"]
            for mv in moves[n_before:]:
                mv.valve = self.valve
                if mv.z0 is None:
                    mv.z0 = mv.z1 = self.z
        return moves


def _junction_speeds(moves, accel, jd):
    n = len(moves)
    vj = np.zeros(n + 1)                      # speed at the start of move i
    for i in range(1, n):
        a, b = moves[i - 1], moves[i]
        if a.kind != "xy" or b.kind != "xy":
            continue
        u = (a.p1[:2] - a.p0[:2]); u /= np.linalg.norm(u)
        w = (b.p1[:2] - b.p0[:2]); w /= np.linalg.norm(w)
        c = np.cos(np.arccos(np.clip(u @ w, -1, 1)) / 2)
        lim = np.inf if c > 0.9999 else np.sqrt(accel * jd * c / max(1 - c, 1e-9))
        vj[i] = min(a.feed, b.feed, lim)
    # accel limits (backward then forward)
    L = np.array([np.linalg.norm(m.p1[:2] - m.p0[:2]) if m.kind == "xy" else 0.0 for m in moves])
    for i in range(n - 1, -1, -1):
        if moves[i].kind == "xy":
            vj[i] = min(vj[i], np.sqrt(vj[i + 1] ** 2 + 2 * accel * L[i]))
    for i in range(n):
        if moves[i].kind == "xy":
            vj[i + 1] = min(vj[i + 1], np.sqrt(vj[i] ** 2 + 2 * accel * L[i]))
    return vj, L


def trajectory(moves: list[Move], accel: float, dt: float = 0.01, jd: float = JUNCTION_DEVIATION_MM,
               t0: float = 0.0):
    """Returns dict of arrays t, x, y, e, valve and z (nozzle height), sampled ~every dt,
    exact move ends included."""
    vj, L = _junction_speeds(moves, accel, jd)
    ts, ps = [np.array([t0])], [moves[0].p0[None, :] if moves else np.zeros((1, 3))]
    vs = [np.array([moves[0].valve if moves else True])]
    zz = lambda v: 0.0 if v is None else v
    zs = [np.array([zz(moves[0].z0) if moves else 0.0])]
    t = t0
    for i, m in enumerate(moves):
        if m.kind == "xy":
            v0, v1, vm = vj[i], vj[i + 1], m.feed
            Li = L[i]
            vp = min(vm, np.sqrt(max((2 * accel * Li + v0 ** 2 + v1 ** 2) / 2, 0)))
            d1 = max((vp ** 2 - v0 ** 2) / (2 * accel), 0)
            d3 = max((vp ** 2 - v1 ** 2) / (2 * accel), 0)
            d2 = max(Li - d1 - d3, 0)
            t1, t3 = (vp - v0) / accel, (vp - v1) / accel
            t2 = d2 / vp if vp > 0 else 0
            T = t1 + t2 + t3
            if T <= 0:
                continue
            tau = np.r_[np.arange(dt, T, dt), T]
            s = np.where(tau < t1, v0 * tau + 0.5 * accel * tau ** 2,
                         np.where(tau < t1 + t2, d1 + vp * (tau - t1),
                                  d1 + d2 + vp * (tau - t1 - t2) - 0.5 * accel * (tau - t1 - t2) ** 2))
            frac = np.clip(s / Li, 0, 1)[:, None]
        elif m.kind == "e":
            T = abs(m.p1[2] - m.p0[2]) / max(m.feed, 1e-6)
            tau = np.r_[np.arange(dt, T, dt), T]
            frac = (tau / T)[:, None]
        else:
            T = m.duration
            if T <= 0:
                continue
            tau = np.r_[np.arange(dt, T, dt), T]
            frac = np.zeros((len(tau), 1))
        ps.append(m.p0 + frac * (m.p1 - m.p0))
        ts.append(t + tau)
        vs.append(np.full(len(tau), m.valve))
        z0, z1 = zz(m.z0), zz(m.z1)
        zs.append(z0 + (tau / T) * (z1 - z0))
        t += T
    tt = np.concatenate(ts)
    pp = np.vstack(ps)
    return {"t": tt, "x": pp[:, 0], "y": pp[:, 1], "e": pp[:, 2], "valve": np.concatenate(vs),
            "z": np.concatenate(zs)}
