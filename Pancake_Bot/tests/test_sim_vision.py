import cv2
import numpy as np
import pytest

from pancakebot.config import MachineConfig
from pancakebot.design.compose import compose
from pancakebot.design.raster import RasterFrame
from pancakebot.design.spec import DesignSpec
from pancakebot.gcode import layer_program
from pancakebot.learning.learner import Learner
from pancakebot.machine.sim_machine import SimMachine
from pancakebot.planner import plan
from pancakebot.runner import Runner
from pancakebot.sim.plant import PlantTruth, extruder_flow
from pancakebot.vision.autocal import dot_program, solve_dots
from pancakebot.vision.calibration import calibrate
from pancakebot.vision.metrics import estimate_offset, measure_lines


def test_marker_calibration_accuracy(cfg):
    cfg.camera.calibration = "markers"            # optional mode: ArUco markers around the pan
    m = SimMachine(cfg)
    cal = calibrate(m.capture(), cfg)
    assert cal.n_markers == 4
    W, H = cfg.workspace_mm
    pts = np.array([[0, 0], [W, 0], [W, H], [0, H], [W / 2, H / 2]], float)    # corners of the travel
    px = cv2.perspectiveTransform(pts.reshape(-1, 1, 2), m.camera.H_mm2cam).reshape(-1, 2)
    assert np.abs(cal.img_to_mm(px) - pts).max() < 0.1


def test_flow_model_conserves_volume():
    tr = PlantTruth.preset("rev_g5", flow_noise=0.0, pulsation=0.0)
    t = np.arange(0, 20, 0.01)
    e = np.clip(t - 1, 0, 5)                       # push 5 units then stop
    q = extruder_flow(t, e, tr, 100.0)
    assert np.isclose(np.sum(q * np.diff(t, prepend=0)), 5 * 100 * tr.gain, rtol=0.01)
    assert q[np.searchsorted(t, 1.05)] < q[np.searchsorted(t, 3.0)]     # lag at the start


def test_offset_estimate_no_bias_and_recovers_truth(cfg):
    """Regression test: even-sized morphology kernels once shifted masks by a pixel."""
    d, _ = compose(DesignSpec(text_lines=["HELLO"], pancake_shape="none"), cfg)
    for off in [(0.0, 0.0), (1.0, -0.5)]:
        m = SimMachine(cfg, PlantTruth.preset("ideal", offset_mm=off))
        job = plan(d, cfg, Learner(path=None))
        m.run_program(layer_program(job, 0, cfg))
        fr = RasterFrame(m.batter.origin, m.batter.ppm, m.batter.shape)
        est = estimate_offset(measure_lines(m.batter.layer_masks[0].astype(np.uint8), fr, job.layers[0]))
        assert np.allclose(est, off, atol=0.15), (off, est)


def test_dot_calibration_without_markers(cfg):
    """No fiducials: the machine pipes 9 dots, the camera solves pixels -> machine mm."""
    m = SimMachine(cfg)
    before = m.capture()
    m.run_program(dot_program(cfg))
    cal = solve_dots(before, m.capture(), cfg)
    tr = m.truth
    pts = np.asarray(cfg.pancake_center_mm) + np.array([[-100, -100], [100, -100], [100, 100], [-100, 100], [0, 0]], float)
    px = cv2.perspectiveTransform((pts * tr.scale + tr.offset_mm).reshape(-1, 1, 2), m.camera.H_mm2cam).reshape(-1, 2)
    assert np.abs(cal.img_to_mm(px) - pts).max() < 0.5      # maps to *commanded* mm: offset absorbed


def dot_photos(cfg):
    """The simulated empty pan and the 9 calibration dots, photographed like the robot does."""
    m = SimMachine(cfg, PlantTruth.preset("ideal"))
    before = m.capture()
    m.run_program(dot_program(cfg))
    return m, before, m.capture()


def calibration_error_mm(cal, m, cfg):
    """Worst error over the pan, in commanded mm, of a calibration made on machine m."""
    pts = np.asarray(cfg.pancake_center_mm) + np.array([[-100, -100], [100, -100], [100, 100], [-100, 100], [0, 0]], float)
    px = cv2.perspectiveTransform((pts * m.truth.scale + m.truth.offset_mm).reshape(-1, 1, 2),
                                  m.camera.H_mm2cam).reshape(-1, 2)
    return np.abs(cal.img_to_mm(px) - pts).max()


def test_dot_calibration_ignores_changes_outside_the_pan(cfg):
    """Only the pan is searched for dots: on the robot, something that changed elsewhere in the picture
    between the two photos was taken for a dot (10 Dec: residual 27.88 mm, so nothing was saved)."""
    m, before, after = dot_photos(cfg)
    after[:, :250] = (235, 240, 245)                   # a white sleeve over the left of the picture
    assert calibration_error_mm(solve_dots(before, after, cfg), m, cfg) < 0.5


def splash(m, cfg, img, at_mm, r_mm):
    """Paint batter onto a photo at pan-floor position at_mm (relative to the pan centre)."""
    p = np.asarray(cfg.pancake_center_mm, float) + at_mm
    ring = p + r_mm * np.c_[np.cos(np.linspace(0, 2 * np.pi, 64)), np.sin(np.linspace(0, 2 * np.pi, 64))]
    px = cv2.perspectiveTransform(ring.reshape(-1, 1, 2), m.camera.H_mm2cam).reshape(-1, 2)
    cv2.fillPoly(img, [np.round(px).astype(np.int32)], (150, 205, 225))


def test_dot_calibration_skips_a_blob_that_is_off_the_grid(cfg):
    """The 9 dots are the 9 blobs that line up as the grid, not just the 9 biggest: batter that dripped into
    the pan between two dots, bigger than a dot, must not be taken for one."""
    m, before, after = dot_photos(cfg)
    splash(m, cfg, after, (-90.0, 20.0), 17.0)
    assert calibration_error_mm(solve_dots(before, after, cfg), m, cfg) < 0.5


def test_dot_calibration_with_a_dot_missing_fails_rather_than_saving_a_wrong_grid(cfg):
    from pancakebot.vision.calibration import CalibrationError
    m, before, after = dot_photos(cfg)
    gone = np.zeros(before.shape[:2], np.uint8)
    p = cv2.perspectiveTransform((np.asarray(cfg.pancake_center_mm, float) + (55.0, 55.0)).reshape(1, 1, 2),
                                 m.camera.H_mm2cam).ravel()
    cv2.circle(gone, (round(p[0]), round(p[1])), 70, 1, -1)
    after[gone > 0] = before[gone > 0]                  # the last dot didn't come out
    splash(m, cfg, after, (-90.0, 20.0), 17.0)          # and a drip landed off the grid
    with pytest.raises(CalibrationError):
        solve_dots(before, after, cfg)


def test_stale_sim_calibration_is_dropped(cfg, tmp_path):
    """A simulated camera is placed from the config, so its calibration must not outlive a
    geometry change; a real camera keeps its homography and only gets the new rectified frame."""
    from pancakebot.vision.autocal import load_calibration, save_calibration
    m = SimMachine(cfg)
    before = m.capture()
    m.run_program(dot_program(cfg))
    cal = solve_dots(before, m.capture(), cfg)
    path = tmp_path / "camera_sim.json"
    save_calibration(cal, path, cfg)
    assert load_calibration(path, cfg, same_geometry=True) is not None
    old = MachineConfig()
    old.workspace_mm, old.pancake_center_mm = (320.0, 320.0), (160.0, 160.0)
    assert load_calibration(path, old, same_geometry=True) is None
    real = load_calibration(path, old)
    assert np.allclose(real.H_img2mm, cal.H_img2mm) and real.size != cal.size


def test_pan_floor_found_not_rim(cfg):
    """The CAD's straight-walled 10" pan: the rim (40 mm higher, so bigger and shifted in the
    image) is within the radius search band and must not be taken for the floor edge."""
    from pancakebot.vision.autocal import detect_pan
    for off in [(0.0, 25.0), (-20.0, 0.0), (25.0, -15.0)]:
        m = SimMachine(cfg, PlantTruth.preset("ideal"), pan_offset_mm=off)
        r = Runner(m, cfg, Learner(path=None))
        cal = r.calibrate_camera()
        fix = detect_pan(cal.rectify(m.capture()), cal, cfg)
        assert fix.found and np.allclose(fix.center_mm, m.camera.pan_center, atol=1.5), (off, fix.center_mm)


def test_pan_found_and_design_centred(cfg):
    m = SimMachine(cfg, PlantTruth.preset("ideal", offset_mm=(1.0, -0.5)), pan_offset_mm=(14.0, -9.0))
    d, _ = compose(DesignSpec(text_lines=["HI"], diameter_mm=110), cfg)
    res = Runner(m, cfg, Learner(path=None)).run(d, "off")
    true_pan = (m.camera.pan_center - (1.0, -0.5))        # pan centre in commanded coordinates
    assert res.pan.found and np.allclose(res.pan.center_mm, true_pan, atol=2.0)
    assert np.allclose(res.job.design.center_mm, res.pan.center_mm)
    assert res.meas.detail_f1 > 0.9 and res.meas.fill_holes < 0.02
    assert np.linalg.norm(res.meas.offset_mm) < 0.25       # the 1.1 mm registration error absorbed by dot calibration
    assert res.served is not None and res.served.shape[2] == 3


def test_roller_pulses_follow_the_rotor():
    """A peristaltic pump pulses once per roller pass: twice the flow, twice as many pulses per second,
    the same number per mL."""
    # 0.5 mL pulses, so 59 s at 100 mm^3/s holds ~10 roller passes (the preset's 2.5 mL would give ~2)
    tr = PlantTruth.preset("rev_g5", flow_noise=0.0, dead_s=0.0, tau_s=0.01, pulse_mm3=500.0)
    t = np.arange(0, 60, 0.005)
    crossings = []
    for rate in (0.1, 0.2):                                 # 100 and 200 mm^3/s at 1000 mm^3 per unit
        q = extruder_flow(t, t * rate, tr, 1000.0)[t > 1]
        crossings.append(int(np.sum(np.diff(np.sign(q - q.mean())) != 0)))
    passes = 59 * 100 * tr.gain / tr.pulse_mm3              # roller passes in 59 s at the lower flow
    assert abs(crossings[0] - 2 * passes) <= 2 and abs(crossings[1] - 2 * crossings[0]) <= 3


def test_valve_stops_flow(cfg):
    """With a nozzle valve closed (the carriage has none, but one can be added), pressurised tubing does not ooze."""
    tr = PlantTruth.preset("rev_g5", flow_noise=0.0, pulsation=0.0, dead_s=0.0)
    t = np.arange(0, 6, 0.01)
    e = np.clip(t, 0, 2) * 0.1                              # pump runs for 2 s then stops
    open_until_2s = t < 2.0
    q_valve = extruder_flow(t, e, tr, 1000.0, valve=open_until_2s)
    q_none = extruder_flow(t, e, tr, 1000.0)
    after = t > 2.0 + tr.valve_delay_s + 0.02
    assert q_valve[after].sum() == 0 and q_none[after].sum() > 0


def test_line_error_is_mean_abs_lateral():
    from pancakebot.vision.metrics import StrokeMeasurement, TrialMeasurement, finalize
    z = np.zeros(4)
    sm = StrokeMeasurement("text", "line", "", 20.0, 3.5, np.zeros((4, 2)), np.zeros((4, 2)), z + 3.5,
                           np.array([0.5, -1.0, np.nan, 3.0]), np.array([True, True, True, False]), z)
    m = finalize(TrialMeasurement(strokes=[sm]))
    assert m.line_err_mm == pytest.approx(0.75)          # NaN and invalid samples skipped
    assert m.summary()["line_err_mm"] == 0.75
    assert finalize(TrialMeasurement()).line_err_mm is None
    # gaps don't count in the error, but they lower how much of the line was found
    gap = StrokeMeasurement("text", "line", "", 20.0, 3.5, np.zeros((4, 2)), np.zeros((4, 2)), z + 3.5,
                            np.array([0.5, -1.0, np.nan, np.nan]), np.array([True, True, False, False]), z,
                            np.array([False, False, True, True]))
    m = finalize(TrialMeasurement(strokes=[gap]))
    assert m.line_err_mm == pytest.approx(0.75) and m.line_found == pytest.approx(0.5)


def test_stopped_pancake_is_not_a_result():
    from pancakebot.learning.learner import Learner
    from pancakebot.vision.metrics import TrialMeasurement
    L = Learner(path=None)
    L.update_from_trial(None, TrialMeasurement(), "off", record=False)     # STOP pressed: not a finished pancake
    assert L.data["machine"]["history"] == []
    L.update_from_trial(None, TrialMeasurement(), "off")                   # "Don't learn": still a result
    assert len(L.data["machine"]["history"]) == 1


def test_calibration_photographs_both_frames_from_park_and_refuses_a_blank_photo(cfg):
    from pancakebot.vision.calibration import CalibrationError

    class Logged(SimMachine):
        def __init__(self, *a, **k):
            super().__init__(*a, **k)
            self.log = []

        def to_photo_spot(self):
            self.log.append("park")
            super().to_photo_spot()

        def run_program(self, lines, progress=None):
            self.log.append("dots")
            super().run_program(lines, progress)

        def capture(self):
            self.log.append(("photo", tuple(self.parser.pos[:2])))
            return super().capture()

    m = Logged(cfg, PlantTruth.preset("ideal"))
    Runner(m, cfg, Learner(path=None)).calibrate_camera()
    spot = tuple(cfg.park_mm)
    assert m.log == ["park", ("photo", spot), "dots", ("photo", spot)]

    m = Logged(cfg, PlantTruth.preset("ideal"))
    m.capture = lambda: np.zeros((cfg.camera.height, cfg.camera.width, 3), np.uint8)   # lens covered
    with pytest.raises(CalibrationError, match="blank"):
        Runner(m, cfg, Learner(path=None)).calibrate_camera()
    assert "dots" not in m.log                            # no batter used


class NoBatter(SimMachine):
    """The pump turns but nothing comes out (10 Dec: for a while no batter reached the pan)."""
    def run_program(self, lines, progress=None):
        pass


def test_each_calibration_attempt_keeps_its_photos_and_result(cfg, tmp_path):
    """Every calibration leaves its two photos and its result in data/calibration/camera_<kind>_attempts/,
    failed or not, so a failure on the robot can be rerun at home (10 Dec: the failing photos were lost)."""
    from pancakebot.vision.calibration import CalibrationError
    path = tmp_path / "camera_sim.json"
    cal = Runner(SimMachine(cfg, PlantTruth.preset("ideal")), cfg, Learner(path=None), calib_path=path).calibrate_camera()
    with pytest.raises(CalibrationError, match="found 0 batter dots"):
        Runner(NoBatter(cfg, PlantTruth.preset("ideal")), cfg, Learner(path=None), calib_path=path).calibrate_camera()
    ok, failed = sorted((tmp_path / "camera_sim_attempts").iterdir())
    assert (ok / "result.txt").read_text().startswith(f"ok: residual {cal.reproj_err_mm:.2f} mm")
    assert "found 0 batter dots" in (failed / "result.txt").read_text()
    again = solve_dots(cv2.imread(str(ok / "before.png")), cv2.imread(str(ok / "after.png")), cfg)
    assert np.allclose(again.H_img2mm, cal.H_img2mm)                       # the photos it used, unchanged


def test_only_the_last_10_calibration_attempts_are_kept(cfg, tmp_path):
    from pancakebot.vision.calibration import CalibrationError
    r = Runner(NoBatter(cfg, PlantTruth.preset("ideal")), cfg, Learner(path=None), calib_path=tmp_path / "camera_sim.json")
    for _ in range(12):
        with pytest.raises(CalibrationError):
            r.calibrate_camera()
    assert len(list((tmp_path / "camera_sim_attempts").iterdir())) == 10


class RobotWithoutBatter(NoBatter):
    kind = "hardware"               # like the robot: never calibrates by itself before a pancake


def test_make_without_calibration_says_why_the_last_calibration_failed(cfg, tmp_path):
    """10 Dec: the star said only "camera not calibrated yet", though a calibration had just run and failed.
    The reason comes from disk, so it survives an app restart (a new Runner)."""
    from pancakebot.vision.calibration import CalibrationError
    path = tmp_path / "camera_hardware.json"
    m = RobotWithoutBatter(cfg, PlantTruth.preset("ideal"))
    with pytest.raises(CalibrationError):
        Runner(m, cfg, Learner(path=None), calib_path=path).calibrate_camera()
    d, _ = compose(DesignSpec(text_lines=["HI"], diameter_mm=110), cfg)
    with pytest.raises(CalibrationError, match="last calibration failed: found 0 batter dots") as e:
        Runner(m, cfg, Learner(path=None), calib_path=path).run(d, "off")
    assert "camera_hardware_attempts" in str(e.value)                     # where its photos are
