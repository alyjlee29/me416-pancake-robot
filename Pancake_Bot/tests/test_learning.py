import numpy as np

from pancakebot.design.compose import compose
from pancakebot.design.spec import DesignSpec, IconSpec
from pancakebot.learning import features as F
from pancakebot.learning.learner import Learner
from pancakebot.learning.sysid import identify, step_test_design
from pancakebot.machine.sim_machine import SimMachine
from pancakebot.runner import Runner
from pancakebot.sim.plant import PlantTruth


def test_class_ilc_improves_on_new_designs(cfg):
    """Different words every trial: learning must generalise, not memorise."""
    cfg.extruder.pressure_relief = False                    # leave the pump's lag for the ILC to learn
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
        res = Runner(SimMachine(cfg, tr), cfg, Learner(path=None)).run(step_test_design(cfg), "off")
        taus[name] = identify(res.meas, cfg)["tau_s"]
    assert taus["long_line"] > 1.5 * taus["rev_g5"]


def test_repeat_key_ignores_where_the_pan_is(cfg):
    """Regression: the pan is re-detected every pancake, so the same design lands
    at slightly different spots - repeat-mode learning must still recognise it."""
    from pancakebot.planner import design_key
    d, _ = compose(DesignSpec(icons=[IconSpec(name="star", size="large")]), cfg)
    assert design_key(d) == design_key(d.translated(1.3, -0.7))
