import numpy as np

from pancakebot.design.compose import compose
from pancakebot.design.spec import DesignSpec, IconSpec
from pancakebot.learning import features as F
from pancakebot.learning.learner import Learner, LearnerConfig
from pancakebot.learning.sysid import identify, run_step_test, steady_width_mm
from pancakebot.machine.sim_machine import SimMachine, true_lines
from pancakebot.runner import Runner
from pancakebot.sim.plant import PlantTruth


def test_class_ilc_improves_on_new_designs(cfg):
    """Different words every trial: learning must generalise, not memorise."""
    cfg.park_mm = (0.0, 290.0)      # the park seeds the stroke order (planner.py), and these word sets' learning
                                    # margins depend on it: keep the order these thresholds were set with
    cfg.extruder.pressure_relief = False                    # leave the pump's lag for the ILC to learn
    cfg.extruder.start_lead = False                         # ... and its dead time
    r = Runner(SimMachine(cfg, PlantTruth.preset("rev_g5")), cfg, Learner(path=None))
    words = [["HAPPY", "BIRTHDAY"], ["GOOD", "MORNING"], ["HELLO", "WORLD"], ["THANK", "YOU"], ["LOVE", "YOU"]]
    scores = [r.run(compose(DesignSpec(text_lines=w), cfg)[0], "class").meas.score for w in words]
    assert np.mean(scores[-2:]) > scores[0] + 3
    assert np.linalg.norm(r.learner.offset()) < 0.5         # dot calibration leaves little to correct


def test_repeat_mode_stores_pointwise_corrections(cfg):
    r = Runner(SimMachine(cfg), cfg, Learner(path=None))
    d, _ = compose(DesignSpec(icons=[IconSpec(name="star", size="large")], pancake_shape="none"), cfg)
    r.run(d, "repeat")
    assert r.learner.data["repeat"]
    assert np.allclose(r.learner.theta("shape"), 0)                         # class model untouched


def test_learner_persistence(tmp_path):
    L = Learner(path=tmp_path / "p.json")
    L.data["classes"]["text"]["theta"] = [0.1] * F.K
    L.save()
    assert np.allclose(Learner(path=tmp_path / "p.json").theta("text"), 0.1)


def test_lag_response_is_lag():
    t = np.linspace(0, 3, 301)
    v = np.full_like(t, 20.0)
    y = F.lag_response(np.ones_like(t), t, v, tau=0.4, dead=0.0)
    assert y[0] < 0.05 and abs(y[-1] - 1) < 0.01 and abs(y[40] - (1 - np.exp(-1))) < 0.03


def test_sysid_tells_a_laggy_dispenser_apart(cfg):
    """The step test sees the lag: the carriage's short outlet against the same pump behind a long, compliant line."""
    taus = {}
    for name, lag in (("rev_g5", None), ("long_line", 0.9)):
        tr = PlantTruth.preset("rev_g5", **({} if lag is None else {"tau_s": lag}))
        taus[name] = identify(run_step_test(SimMachine(cfg, tr), cfg).meas, cfg)["tau_s"]
    assert taus["long_line"] > 1.5 * taus["rev_g5"]
    assert cfg.extruder.start_lead                          # the step test turns the lead off on a copy


def test_shared_model_carries_over_to_new_classes(cfg):
    """The pump is the same for every class: what text teaches, a logo starts with."""
    cfg.park_mm = (0.0, 290.0)      # the park seeds the stroke order (planner.py), and these word sets' learning
                                    # margins depend on it: keep the order these thresholds were set with
    for shared in (True, False):
        L = Learner(path=None, cfg=LearnerConfig(shared=shared))
        Runner(SimMachine(cfg), cfg, L).run(compose(DesignSpec(text_lines=["HELLO"]), cfg)[0], "class")
        if shared:
            machine = np.asarray(L.data["machine"]["theta"])
            assert abs(machine[0]) > 0.02 and np.allclose(L.theta("logo"), machine)
            assert np.linalg.norm(L.data["classes"]["text"]["theta"]) < 0.5 * np.linalg.norm(machine)  # delta small
        else:
            assert np.allclose(L.theta("logo"), 0) and np.linalg.norm(L.theta("text")) > 0.02


def test_warm_start_from_the_step_test(cfg):
    L = Learner(path=None)
    L.configure(cfg)
    assert np.allclose(L.theta("text"), 0)                  # not measured yet
    cfg.extruder.steady_width_ratio = 0.8                   # lines came out 20% thin
    L.configure(cfg)
    assert np.isclose(L.theta("text")[0], 0.25) and np.isclose(L.theta("logo")[0], 0.25)
    assert np.allclose(L.theta("fill"), 0)                  # fills learn their own bias from coverage


def test_camera_width_bias(cfg):
    """The simulated camera reads lines wider than the batter is; width_bias_mm takes that off."""
    from pancakebot.design.raster import RasterFrame
    from pancakebot.planner import PlannedStroke
    from pancakebot.vision.metrics import measure_lines
    m = SimMachine(cfg)
    res = run_step_test(m, cfg)
    assert 0.1 < steady_width_mm(res.meas.strokes) - steady_width_mm(true_lines(m, res.job)) < 0.6
    fr = RasterFrame(np.zeros(2), 4.0, (200, 400))
    mask = np.zeros(fr.shape, np.uint8)
    mask[92:108, 40:360] = 1                                # a 4 mm bar along y = 25 mm
    tgt = np.c_[np.arange(20.0, 81.0), np.full(61, 25.0)]
    ps = PlannedStroke(0, 0, 0, "text", "line", False, tgt, tgt, 3.5, 20.0, np.ones(61))
    raw, cal = measure_lines(mask, fr, [ps])[0], measure_lines(mask, fr, [ps], width_bias_mm=0.5)[0]
    assert np.allclose(cal.width_meas[raw.valid], raw.width_meas[raw.valid] - 0.5)


def test_repeat_key_ignores_where_the_pan_is(cfg):
    """Regression: the pan is re-detected every pancake, so the same design lands
    at slightly different spots - repeat-mode learning must still recognise it."""
    from pancakebot.planner import design_key
    d, _ = compose(DesignSpec(icons=[IconSpec(name="star", size="large")]), cfg)
    assert design_key(d) == design_key(d.translated(1.3, -0.7))
