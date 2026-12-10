"""One pancake = one ILC trial.

  photo of the empty pan (camera calibration + background + find the pan)
  -> centre the design in the pan -> plan -> for each shade layer:
  draw, park, photo, segment, measure -> dwell -> evaluate fill -> learn.
"""
from __future__ import annotations

import shutil
import traceback
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from .config import DATA_DIR, ROOT, MachineConfig
from .gcode import layer_program
from .geometry import Design
from .learning.learner import Learner
from .machine.base import Machine
from .planner import Job, plan
from .vision.autocal import (PanFix, check_setup_photo, detect_pan, dot_program, load_calibration, save_calibration,
                             solve_dots)
from .vision.calibration import Calibration, CalibrationError, calibrate
from .vision.metrics import (TrialMeasurement, finalize, estimate_offset, measure_lines, rect_frame,
                             target_mask, tolerance_scores)
from .vision.segment import segment

KEEP_ATTEMPTS = 10                  # calibration attempts kept on disk, each ~3 MB


@dataclass
class TrialResult:
    job: Job
    meas: TrialMeasurement
    report: dict
    frames: dict = field(default_factory=dict)      # name -> BGR image
    served: np.ndarray | None = None
    pan: PanFix | None = None


class Runner:
    def __init__(self, machine: Machine, cfg: MachineConfig, learner: Learner, calib_path: Path | None = None):
        self.machine = machine
        self.cfg = cfg
        self.learner = learner
        learner.configure(cfg)
        self.calib_path = calib_path or DATA_DIR / "calibration" / f"camera_{machine.kind}.json"
        self.calib: Calibration | None = None
        if cfg.camera.calibration == "dots":
            # a simulated camera is placed from the config, so its calibration goes stale when the
            # geometry changes; a real camera's calibration only gets the new rectified frame
            self.calib = load_calibration(self.calib_path, cfg, same_geometry=self.auto_calibrate)
        self.abort = False

    # ------------------------------------------------------------ camera calibration
    @property
    def auto_calibrate(self) -> bool:
        return self.machine.kind in ("sim", "hil")       # simulated batter: free to make a mess

    def calibrate_camera(self, on_event=None) -> Calibration:
        """Home, photograph the empty pan from park, dispense 9 batter dots at known spots, photograph
        them from the same spot and solve camera px -> machine mm from the difference.
        Run once after mounting the camera or changing the leg height."""
        emit = on_event or (lambda e: None)
        cfg = self.cfg
        frames = {}
        try:
            self.machine.new_pancake()
            emit({"stage": "calibrating", "message": "homing, then a photo of the empty pan"})
            self.machine.to_photo_spot()
            frames["before"] = before = self.machine.capture()
            check_setup_photo(before)
            emit({"stage": "calibrating", "message": "dispensing 9 calibration dots"})
            self.machine.run_program(dot_program(cfg))      # ends at park, where `before` was taken
            frames["after"] = after = self.machine.capture()
            cal = solve_dots(before, after, cfg)
        except Exception as e:
            self._record_attempt(frames, f"failed: {type(e).__name__}: {e}")
            raise
        self._record_attempt(frames, f"ok: residual {cal.reproj_err_mm:.2f} mm")
        save_calibration(cal, self.calib_path, cfg)
        self.calib = cal
        # registration learned against the old camera calibration no longer applies
        self.learner.data["machine"]["offset_mm"] = [0.0, 0.0]
        self.learner.save()
        self.machine.new_pancake()
        emit({"stage": "calibrated", "residual_mm": round(cal.reproj_err_mm, 3),
              "message": f"camera calibrated ({cal.reproj_err_mm:.2f} mm residual). "
                         + ("" if self.auto_calibrate else "Wipe the dots out of the pan.")})
        self.last_calibration_frames = {"dots_before": before, "dots_after": after}
        return cal

    @property
    def attempts_dir(self) -> Path:
        """One folder per calibration, named by its time: its photos and result (data/calibration/camera_<kind>_attempts)."""
        return self.calib_path.with_name(self.calib_path.stem + "_attempts")

    def _record_attempt(self, frames: dict, result: str):
        """Keep a calibration's photos (lossless, so it can be rerun) and result; only the last KEEP_ATTEMPTS."""
        d = self.attempts_dir / datetime.now().strftime("%Y-%m-%d_%H-%M-%S-%f")
        try:
            d.mkdir(parents=True)
            for name, img in frames.items():
                cv2.imwrite(str(d / f"{name}.png"), img)
            (d / "result.txt").write_text(result + "\n")
            for old in sorted(p for p in self.attempts_dir.iterdir() if p.is_dir())[:-KEEP_ATTEMPTS]:
                shutil.rmtree(old)
        except OSError:
            traceback.print_exc()                       # a full disk must not hide why the calibration failed

    def _calibration_for(self, img) -> Calibration:
        if self.cfg.camera.calibration == "markers":
            try:
                self.calib = calibrate(img, self.cfg)
            except CalibrationError:
                if self.calib is None:
                    raise
            return self.calib
        if self.calib is None:
            why = self.last_calibration_failure()
            raise CalibrationError("camera not calibrated yet: " + (
                f"the last calibration failed: {why}. Press 'Calibrate camera' to try again" if why else
                "press 'Calibrate camera' (the machine pipes 9 batter dots into the pan once)"))
        return self.calib

    def last_calibration_failure(self) -> str | None:
        """Why the newest calibration attempt failed and where its photos are; None if it didn't fail or none ran."""
        try:
            d = max(p for p in self.attempts_dir.iterdir() if p.is_dir())
            result = (d / "result.txt").read_text().strip()
        except (OSError, ValueError):                   # no attempts yet
            return None
        if not result.startswith("failed: "):
            return None
        reason = result.removeprefix("failed: ").split(": ", 1)[-1]      # without the error's class name
        try:
            d = d.relative_to(ROOT)                     # data/calibration/..., from the Pancake_Bot folder
        except ValueError:
            pass
        return f"{reason} (its photos: {d})"

    # ------------------------------------------------------------ one pancake
    def run(self, design: Design, mode: str = "class", on_event=None) -> TrialResult:
        cfg = self.cfg
        emit = on_event or (lambda e: None)
        self.abort = False
        if cfg.camera.calibration == "dots" and self.calib is None and self.auto_calibrate:
            self.calibrate_camera(on_event)
        self.machine.new_pancake()
        self.machine.to_photo_spot()                     # the empty pan from where the layer photos are taken
        img0 = self.machine.capture()
        calib = self._calibration_for(img0)
        bg = calib.rectify(img0)
        fr = rect_frame(calib)

        pan = None
        if cfg.pan.detect:
            pan = detect_pan(bg, calib, cfg)
            emit({"stage": "pan", "found": pan.found, "message": pan.message})
            shift = pan.center_mm - np.asarray(design.center_mm)
            design = design.translated(float(shift[0]), float(shift[1]))
            room = pan.flat_diameter_mm - 2 * cfg.pan.margin_mm
            if design.diameter_mm > room + 1e-6:
                emit({"stage": "warning", "message": f"a {design.diameter_mm:.0f} mm pancake is wider than the "
                                                     f"{room:.0f} mm usable pan floor - pick a smaller size"})
        job = plan(design, cfg, self.learner, repeat=(mode == "repeat"))
        # all layers up front: a stroke outside the workspace stops the job before anything moves
        programs = [layer_program(job, li, cfg) for li in range(len(job.layers))]
        emit({"stage": "planned", "stats": job.stats, "layers": len(job.layers)})

        roi = np.zeros(fr.shape, np.uint8)
        if pan is not None and pan.found:
            c = fr.to_px(pan.center_mm[None])[0]
            cv2.circle(roi, (int(c[0]), int(c[1])), int(pan.flat_diameter_mm / 2 * fr.ppm), 1, -1)
        else:
            (u0, v0), (u1, v1) = fr.to_px(np.array([[0, 0], cfg.workspace_mm])).astype(int)
            roi[max(v0, 0):v1, max(u0, 0):u1] = 1
        frames = {"empty": img0}
        meas = TrialMeasurement()
        prev = np.zeros(fr.shape, np.uint8)
        mask = prev
        for li, layer in enumerate(job.layers):
            if self.abort:
                break
            emit({"stage": "drawing", "layer": li, "shade": job.shades[li], "strokes": len(layer)})
            self.machine.run_program(programs[li])
            img = self.machine.capture()
            if cfg.camera.calibration == "markers":
                try:
                    calib = self._calibration_for(img)
                except CalibrationError:
                    pass
            rect = calib.rectify(img)
            mask = segment(rect, bg, roi)
            frames[f"layer{li}"] = img
            lines = [ps for ps in layer if ps.role == "line"]
            if lines:
                sms = measure_lines(mask, fr, lines, cfg.camera.width_bias_mm)
                meas.strokes += sms
                new = mask & (1 - cv2.dilate(prev, np.ones((3, 3), np.uint8)))
                iou, p, r, f1 = tolerance_scores(new, target_mask(fr, lines), fr)
                meas.detail_iou, meas.precision, meas.recall, meas.detail_f1 = iou, p, r, f1
                frames[f"overlay{li}"] = overlay(rect, mask, target_mask(fr, lines))
            emit({"stage": "measured", "layer": li})
            self.machine.wait(job.dwell_s[li])
            prev = mask

        fills = [ps for layer in job.layers for ps in layer if ps.role == "fill"]
        if fills and not self.abort:
            T = target_mask(fr, [ps for layer in job.layers for ps in layer]).astype(bool)
            O = mask.astype(bool)
            se = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (int(2 * fr.ppm) | 1,) * 2)
            Td = cv2.dilate(T.astype(np.uint8), se).astype(bool)
            meas.fill_holes = float((T & ~O).sum() / max(T.sum(), 1))
            meas.fill_spill = float((O & ~Td).sum() / max(T.sum(), 1))
            meas.fill_error = meas.fill_spill - meas.fill_holes
        meas.offset_mm = estimate_offset(meas.strokes)
        finalize(meas)
        report = self.learner.update_from_trial(job, meas, mode if not self.abort else "off", design.title,
                                                record=not self.abort)
        served = self.machine.served_preview(job)
        emit({"stage": "done", "summary": meas.summary(), "report": report})
        return TrialResult(job, meas, report, frames, served, pan)


def overlay(rect: np.ndarray, obs: np.ndarray, tgt: np.ndarray) -> np.ndarray:
    """Green = target bead, red = batter where it shouldn't be, yellow = both."""
    out = (rect.astype(np.float32) * 0.45)
    t = tgt.astype(bool)
    o = obs.astype(bool)
    out[t & o] = (0, 220, 255)
    out[t & ~o] = (0, 200, 0)
    out[~t & o] = (0, 0, 230)
    return np.flipud(out.astype(np.uint8)).copy()      # display with +Y up
