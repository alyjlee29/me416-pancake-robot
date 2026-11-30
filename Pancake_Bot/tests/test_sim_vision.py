import cv2
import numpy as np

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
    pts = np.array([[0, 0], [220, 0], [220, 220], [0, 220], [110, 110]], float)
    px = cv2.perspectiveTransform(pts.reshape(-1, 1, 2), m.camera.H_mm2cam).reshape(-1, 2)
    assert np.abs(cal.img_to_mm(px) - pts).max() < 0.1


def test_flow_model_conserves_volume():
    tr = PlantTruth.preset("method2_syringe", flow_noise=0.0)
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
    pts = np.array([[60, 60], [260, 60], [260, 260], [60, 260], [160, 160]], float)
    px = cv2.perspectiveTransform((pts * tr.scale + tr.offset_mm).reshape(-1, 1, 2), m.camera.H_mm2cam).reshape(-1, 2)
    assert np.abs(cal.img_to_mm(px) - pts).max() < 0.5      # maps to *commanded* mm: offset absorbed


def test_pan_found_and_design_centred(cfg):
    m = SimMachine(cfg, PlantTruth.preset("ideal", offset_mm=(1.0, -0.5)), pan_offset_mm=(14.0, -9.0))
    d, _ = compose(DesignSpec(text_lines=["HI"], diameter_mm=110), cfg)
    res = Runner(m, cfg, Learner(path=None)).run(d, "off")
    true_pan = (m.camera.pan_center - (1.0, -0.5))        # pan centre in commanded coordinates
    assert res.pan.found and np.allclose(res.pan.center_mm, true_pan, atol=2.0)
    assert np.allclose(res.job.design.center_mm, res.pan.center_mm)
    assert res.meas.detail_f1 > 0.9 and res.meas.fill_holes < 0.02
    assert np.linalg.norm(res.meas.offset_mm) < 0.2        # registration absorbed by dot calibration
    assert res.served is not None and res.served.shape[2] == 3


def test_valve_stops_flow(cfg):
    """With a nozzle valve closed, a pressurised hose does not ooze."""
    tr = PlantTruth.preset("pump_hose", flow_noise=0.0, pulsation=0.0, dead_s=0.0)
    t = np.arange(0, 6, 0.01)
    e = np.clip(t, 0, 2) * 0.1                              # pump runs for 2 s then stops
    open_until_2s = t < 2.0
    q_valve = extruder_flow(t, e, tr, 1000.0, valve=open_until_2s)
    q_none = extruder_flow(t, e, tr, 1000.0)
    after = t > 2.0 + tr.valve_delay_s + 0.02
    assert q_valve[after].sum() == 0 and q_none[after].sum() > 0
