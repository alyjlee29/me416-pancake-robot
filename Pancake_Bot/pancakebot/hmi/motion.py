"""Motion playback for the HMI's 3D views.

Turns what the machine did for one pancake (or what it would do, for a design
that hasn't run yet) into a compact timeline the browser replays on the CAD
model of the gantry:

  frames  nozzle x/y/z every 50 ms (z is fixed: the carriage has no Z axis), plus
          the commanded pump flow and the batter flow that actually left the nozzle
          (the simulated pump lags and pulses, and the batter takes a moment to fall:
          what the learning corrects)
  layers  start/end time, shade, stroke start times, the dwell that follows
  batter  for the simulator: a small PNG saying when batter first landed on each
          0.4 mm pixel of the griddle and in which layer, so the 3D pan fills in
          exactly as the simulated batter did, in step with the nozzle

Everything is in machine millimetres (the G-code frame). The browser places it
on the CAD model.
"""
from __future__ import annotations

import base64

import cv2
import numpy as np

from ..config import MachineConfig
from ..gcode import layer_program
from ..sim.motion import GcodeParser, trajectory

FRAME_HZ = 20.0
T_STEP_S = 0.05          # time resolution of the batter map (16 bits -> ~55 min)


def _resample(traj: dict, q: np.ndarray | None, cfg: MachineConfig, step: float):
    """Uniformly resample one program's trajectory. Positions are point samples;
    flows are bin averages (volume-preserving, so short retract pulses survive)."""
    t = np.asarray(traj["t"], float)
    t0, t1 = float(t[0]), float(t[-1])
    tk = np.arange(t0, t1, step)
    if len(tk) == 0 or t1 - tk[-1] >= 0.5 * step:
        tk = np.r_[tk, t1]
    else:
        tk[-1] = t1
    if len(tk) < 2:
        tk = np.array([t0, max(t1, t0 + 1e-3)])
    x = np.interp(tk, t, traj["x"])
    y = np.interp(tk, t, traj["y"])
    if "z" in traj:
        z = np.interp(tk, t, traj["z"])
    else:
        z = None
    dtk = np.diff(tk)
    E = np.interp(tk, t, traj["e"]) * cfg.extruder.mm3_per_unit
    qc = np.r_[np.diff(E) / dtk, 0.0]                       # commanded displacement, mm^3/s
    if q is not None:
        V = np.cumsum(np.asarray(q, float) * np.diff(t, prepend=t[0]))
        qa = np.r_[np.diff(np.interp(tk, t, V)) / dtk, 0.0]  # batter out of the nozzle, mm^3/s
    else:
        qa = None
    return tk, x, y, z, qc, qa


def _drop_stationary(cols: list[np.ndarray]) -> np.ndarray:
    """Indices to keep: removes frames inside runs where nothing changes (dwells,
    parked layers). The browser interpolates between the frames that remain."""
    A = np.vstack(cols).T
    same_prev = np.r_[False, np.all(A[1:] == A[:-1], axis=1)]
    same_next = np.r_[np.all(A[1:] == A[:-1], axis=1), False]
    return np.flatnonzero(~(same_prev & same_next))


def _timeline(entries: list[dict], job, cfg: MachineConfig, z_known: bool) -> tuple[dict, list]:
    T, X, Y, Z, QC, QA = [], [], [], [], [], []
    have_q = all(e.get("q") is not None for e in entries)
    layers = []
    for li, ent in enumerate(entries):
        tk, x, y, z, qc, qa = _resample(ent["traj"], ent.get("q"), cfg, 1.0 / FRAME_HZ)
        if z is None or not cfg.z.enabled:
            # no reported nozzle height: down while the pump pushes, up otherwise
            z = np.where(qc > 1e-6, cfg.z.draw_mm, cfg.z.travel_mm if cfg.z.enabled else cfg.z.draw_mm)
        down = z <= cfg.z.draw_mm + 0.05
        pushing = qc > 1e-6
        on = down & pushing if z_known and cfg.z.enabled else pushing
        starts = np.flatnonzero(on & ~np.r_[False, on[:-1]])
        shade = job.shades[li] if li < len(job.shades) else "light"
        layers.append({"index": li, "shade": shade,
                       "strokes": len(job.layers[li]) if li < len(job.layers) else int(len(starts)),
                       "t0": round(float(tk[0]), 3), "t1": round(float(tk[-1]), 3),
                       "dwell_s": float(job.dwell_s[li]) if li < len(job.dwell_s) else 0.0,
                       "stroke_t": np.round(tk[starts], 2).tolist()})
        T.append(tk), X.append(x), Y.append(y), Z.append(z), QC.append(qc)
        QA.append(qa if have_q else np.zeros_like(qc))
    t = np.concatenate(T)
    cols = [np.round(np.concatenate(X), 2), np.round(np.concatenate(Y), 2), np.round(np.concatenate(Z), 2),
            np.round(np.concatenate(QC), 1), np.round(np.concatenate(QA), 1)]
    keep = _drop_stationary(cols)
    frames = {"t": np.round(t[keep], 3).tolist(), "x": cols[0][keep].tolist(), "y": cols[1][keep].tolist(),
              "z": cols[2][keep].tolist(), "qc": cols[3][keep].tolist(),
              "q": cols[4][keep].tolist() if have_q else None}
    return frames, layers


def _batter_map(batter) -> dict | None:
    """When batter first covered each griddle pixel, and in which layer, as a PNG:
    R,G = time in T_STEP_S units (high, low byte), B = layer + 1 (0 = no batter)."""
    cov = batter.covered
    if not cov.any():
        return None
    layer = np.zeros(cov.shape, np.uint8)
    for k, m in enumerate(batter.layer_masks):
        layer[(layer == 0) & m] = min(k + 1, 255)
    layer[~cov] = 0
    tf = np.where(np.isfinite(batter.t_first), batter.t_first, batter.clock)
    tq = np.clip(np.round(tf / T_STEP_S), 0, 65535).astype(np.uint16)
    rows, cols = np.flatnonzero(cov.any(1)), np.flatnonzero(cov.any(0))
    r0, r1 = max(rows[0] - 2, 0), min(rows[-1] + 3, cov.shape[0])
    c0, c1 = max(cols[0] - 2, 0), min(cols[-1] + 3, cov.shape[1])
    img = np.zeros((r1 - r0, c1 - c0, 3), np.uint8)               # OpenCV order: B, G, R
    img[..., 0] = layer[r0:r1, c0:c1]
    img[..., 1] = (tq[r0:r1, c0:c1] & 0xFF).astype(np.uint8)
    img[..., 2] = (tq[r0:r1, c0:c1] >> 8).astype(np.uint8)
    img[~cov[r0:r1, c0:c1]] = 0
    ok, png = cv2.imencode(".png", img)
    if not ok:
        return None
    mm = 1.0 / batter.ppm
    # pixel (row j, col i) holds the batter at x = origin_x + i*mm, y = origin_y + j*mm
    return {"png": base64.b64encode(png.tobytes()).decode("ascii"),
            "origin_mm": [round(float(batter.origin[0] + c0 * mm), 3), round(float(batter.origin[1] + r0 * mm), 3)],
            "mm_per_px": mm, "size_px": [int(c1 - c0), int(r1 - r0)], "t_step_s": T_STEP_S}


def _common(cfg: MachineConfig, job, pan_center, camera_mm=None) -> dict:
    return {
        "title": job.design.title,
        "category": job.design.category,
        "cfg": {"pancake_center_mm": list(cfg.pancake_center_mm), "workspace_mm": list(cfg.workspace_mm),
                "park_mm": list(cfg.park_mm), "z_enabled": cfg.z.enabled, "z_draw_mm": cfg.z.draw_mm,
                "z_travel_mm": cfg.z.travel_mm, "z_clear_mm": cfg.z.clear_mm, "line_width_mm": cfg.line_width_mm,
                "fill_width_mm": cfg.fill_width_mm, "mm3_per_unit": cfg.extruder.mm3_per_unit,
                "capacity_mm3": cfg.extruder.capacity_mm3},
        "pan": {"center_mm": [round(float(v), 2) for v in pan_center],
                "rim_diameter_mm": cfg.pan.rim_diameter_mm, "flat_diameter_mm": cfg.pan.flat_diameter_mm,
                "wall_height_mm": cfg.pan.wall_height_mm},
        "camera_mm": None if camera_mm is None else [round(float(v), 1) for v in camera_mm],
        "design_center_mm": [round(float(v), 2) for v in job.design.center_mm],
        "diameter_mm": job.design.diameter_mm,
    }


def planned_motion(job, cfg: MachineConfig) -> dict:
    """What the machine would do for this job: the same G-code, through the same
    motion planner the simulator uses. No batter (nothing has been dispensed)."""
    parser = GcodeParser(cfg)
    parser.pos[:2] = cfg.park_mm
    t, entries = 0.0, []
    for li in range(len(job.layers)):
        moves = parser.parse(layer_program(job, li, cfg))      # raises WorkspaceError off the gantry
        if not moves:
            continue
        traj = trajectory(moves, cfg.accel_mm_s2, t0=t)
        entries.append({"traj": traj, "q": None})
        t = float(traj["t"][-1]) + job.dwell_s[li]
    out = _common(cfg, job, cfg.pancake_center_mm)
    if not entries:
        return out | {"source": "planned", "frames": None, "layers": [], "duration_s": 0.0, "batter": None}
    frames, layers = _timeline(entries, job, cfg, z_known=True)
    return out | {"source": "planned", "frames": frames, "layers": layers,
                  "duration_s": round(frames["t"][-1], 2), "batter": None}


def run_motion(machine, job, cfg: MachineConfig, pan=None) -> dict:
    """What the machine actually did for the last pancake. Simulator / HIL: the logged
    trajectories, real nozzle outflow and the batter map. Real robot: nothing is logged,
    so fall back to the planned motion of the job that ran."""
    log = list(getattr(machine, "motion_log", None) or [])
    if not log:
        return planned_motion(job, cfg) | {"source": "run_planned", "machine": machine.kind}
    log = log[-len(job.layers):] if len(job.layers) else log
    cam = getattr(machine, "camera", None)
    if cam is not None and hasattr(cam, "pan_center"):
        pan_center = cam.pan_center                        # where the simulated pan really is
    elif pan is not None and getattr(pan, "found", False):
        pan_center = pan.center_mm
    else:
        pan_center = cfg.pancake_center_mm
    camera_mm = None
    if cam is not None and hasattr(cam, "R") and hasattr(cam, "t"):
        camera_mm = -np.asarray(cam.R).T @ np.asarray(cam.t)  # camera centre in machine mm
    z_known = all("z" in e["traj"] for e in log)
    frames, layers = _timeline(log, job, cfg, z_known=z_known)
    batter = getattr(machine, "batter", None)
    return _common(cfg, job, pan_center, camera_mm) | {
        "source": "run", "machine": machine.kind, "z_estimated": not z_known,
        "frames": frames, "layers": layers, "duration_s": round(frames["t"][-1], 2),
        "batter": _batter_map(batter) if batter is not None else None}
