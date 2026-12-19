import numpy as np

from pancakebot.design.compose import compose
from pancakebot.design.spec import DesignSpec
from pancakebot.gcode import full_program, layer_program
from pancakebot.learning.learner import Learner
from pancakebot.planner import plan
from pancakebot.sim.motion import GcodeParser, trajectory


def test_mirror_for_flip(cfg):
    d, _ = compose(DesignSpec(text_lines=["L"], pancake_shape="none"), cfg)
    job = plan(d, cfg, Learner(path=None))
    cx = d.center_mm[0]
    served = np.vstack([s.pts for s in d.all_strokes()])
    griddle = np.vstack([s.target for s in job.layers[0]])
    # the foot of the "L" points +X when served, so it must point -X on the griddle
    assert served[:, 0].max() - cx > 0 and griddle[:, 0].min() < cx - (served[:, 0].max() - cx) + 1.0


def test_extruded_volume_matches_plan(cfg):
    """Every stroke pumps its planned volume plus the prime; the rest of each push is sucked back."""
    d, _ = compose(DesignSpec(text_lines=["HI"]), cfg)
    job = plan(d, cfg, Learner(path=None))
    for lead in (True, False):
        cfg.extruder.start_lead = lead
        for li in range(len(job.layers)):
            moves = GcodeParser(cfg).parse(layer_program(job, li, cfg))
            pumped = sum(m.p1[2] - m.p0[2] for m in moves) * cfg.extruder.mm3_per_unit
            planned = sum(float(np.sum(np.diff(ps.s) * 0.5 * (ps.flow[1:] + ps.flow[:-1]))) * cfg.mm3_per_mm(ps.role)
                          for ps in job.layers[li])
            prime = cfg.extruder.prime_mm3 * len(job.layers[li])
            assert abs(pumped - planned - prime) / planned < 1e-3


def test_stream_fraction_runs_the_pump_near_the_calibration_rate(cfg):
    """extruder.stream_fraction: every stroke turns the pump at that share of its top speed (the calibration
    dots' rate), whatever the line needs, so batter streams; never faster than the top speed ($112)."""
    cfg.extruder.stream_fraction = 0.9
    top = cfg.gcode.pump_max_steps_s / cfg.gcode.pump_steps_per_unit          # units/s
    job = plan(compose(DesignSpec(text_lines=["HI"]), cfg)[0], cfg, Learner(path=None))
    for lead in (False, True):
        cfg.extruder.start_lead = lead
        moves = [m for li in range(len(job.layers)) for m in GcodeParser(cfg).parse(layer_program(job, li, cfg))]
        drawing = [abs(m.p1[2] - m.p0[2]) / (np.linalg.norm(m.p1[:2] - m.p0[:2]) / m.feed) for m in moves
                   if m.kind == "xy" and abs(m.p1[2] - m.p0[2]) > 1e-4]
        pump_only = [m.feed for m in moves if m.kind == "e"]
        assert np.isclose(np.median(drawing), 0.9 * top, rtol=0.01)
        assert max(pump_only) <= top * 1.001
        if not lead:     # every move, push and suck-back too (with the lead, the 1 mm moves where the pump
            assert np.allclose(drawing + pump_only, 0.9 * top, rtol=0.01)   # catches up ask more: $112 caps them)


def test_retract_balances_prime(cfg):
    cfg.extruder.start_lead = False                         # all the line's batter then goes out during XY moves
    d, _ = compose(DesignSpec(text_lines=["I"], pancake_shape="none"), cfg)
    job = plan(d, cfg, Learner(path=None))
    moves = GcodeParser(cfg).parse(layer_program(job, 0, cfg))
    e_only = [m.p1[2] - m.p0[2] for m in moves if m.kind == "e"]
    ext = cfg.extruder
    digit = 1e-5 * ext.mm3_per_unit                         # G-code writes pump positions to 5 decimals
    assert np.isclose(sum(e_only) * ext.mm3_per_unit, ext.prime_mm3 * len(job.layers[0]), atol=len(e_only) * digit)


def test_pump_runs_ahead_by_the_dead_time(cfg):
    """Batter takes dead_s to reach the pan, so the pump runs that far ahead: lines come out as thick at
    the start and the end as in the middle (without the lead: thin start, blob at the end)."""
    from pancakebot.geometry import arclength
    from pancakebot.learning.sysid import step_test_design
    from pancakebot.machine.sim_machine import SimMachine, true_lines
    from pancakebot.runner import Runner
    from pancakebot.sim.plant import PlantTruth

    def start_end_vs_middle(lead):
        cfg.extruder.start_lead = lead
        m = SimMachine(cfg, PlantTruth.preset("rev_g5", pulsation=0.0, flow_noise=0.0))
        res = Runner(m, cfg, Learner(path=None)).run(step_test_design(cfg), "off")
        zone = {"start": [], "mid": [], "end": []}
        for sm in true_lines(m, res.job):
            s = arclength(sm.target_pts)
            for k, sel in (("start", s <= 5), ("mid", (s > 30) & (s < s[-1] - 30)), ("end", s >= s[-1] - 5)):
                zone[k].append(sm.rel_err[sm.valid & sel])
        z = {k: np.mean(np.concatenate(v)) for k, v in zone.items()}
        return z["start"] - z["mid"], z["end"] - z["mid"]

    start, end = start_end_vs_middle(False)
    assert start < -0.12 and end > 0.1
    start, end = start_end_vs_middle(True)
    assert abs(start) < 0.08 and abs(end) < 0.08
    lines = layer_program(plan(step_test_design(cfg), cfg, Learner(path=None)), 0, cfg)
    i = next(i for i, ln in enumerate(lines) if ln.startswith("G1 X"))
    assert lines[i - 1].startswith(f"G1 {cfg.gcode.extruder_axis}")       # the pump starts before the nozzle moves


def test_grbl_dialect(grbl_cfg):
    d, _ = compose(DesignSpec(text_lines=["HI"]), grbl_cfg)
    lines = full_program(plan(d, grbl_cfg, Learner(path=None)), grbl_cfg)
    txt = "\n".join(lines)
    assert "G92 Z0" in txt and " A" not in txt and " E" not in txt and "G4 P" in txt and "$H" in txt \
        and "M82" not in txt


def test_pump_on_z_by_default(cfg):
    """The carriage has no Z lift, so the pump takes Z (3-axis Arduino GRBL has no A axis)."""
    d, _ = compose(DesignSpec(text_lines=["HI"]), cfg)
    txt = "\n".join(full_program(plan(d, cfg, Learner(path=None)), cfg))
    assert cfg.gcode.extruder_axis == "Z" and "G92 Z0" in txt and " A" not in txt


def test_fixed_nozzle_never_moves(cfg):
    """The carriage has no Z lift: the nozzle stays put, and passes over the pan wall to park."""
    d, _ = compose(DesignSpec(text_lines=["HI"], pancake_shape="none"), cfg)
    job = plan(d, cfg, Learner(path=None))
    assert not cfg.z.enabled
    tr = trajectory(GcodeParser(cfg).parse(layer_program(job, 0, cfg)), cfg.accel_mm_s2)
    assert np.allclose(tr["z"], cfg.z.draw_mm) and cfg.z.draw_mm > cfg.pan.wall_height_mm
    cfg.gcode.extruder_axis = "A"                   # pump off Z: then no Z word is written at all
    assert not any(" Z" in ln or ln.startswith("G1 Z") for ln in full_program(job, cfg))


def test_fixed_nozzle_too_low_for_the_pan_wall_is_refused(cfg):
    import pytest

    from pancakebot.gcode import WorkspaceError
    cfg.z.draw_mm = 30.0                                   # under a 40 mm wall: parking outside the pan would hit it
    d, _ = compose(DesignSpec(text_lines=["HI"]), cfg)
    with pytest.raises(WorkspaceError, match="pan wall"):
        layer_program(plan(d, cfg, Learner(path=None)), 0, cfg)


def test_nozzle_lifts_for_travel(cfg):
    """With a Z unit (not on this carriage) the nozzle drops to pipe and lifts for every travel move."""
    cfg.z.enabled, cfg.z.draw_mm = True, 2.0
    cfg.gcode.extruder_axis = "A"                   # the lift takes Z, so the pump moves to A
    d, _ = compose(DesignSpec(text_lines=["HI"], pancake_shape="none"), cfg)
    lines = layer_program(plan(d, cfg, Learner(path=None)), 0, cfg)
    z, g0 = None, []
    for line in lines:
        if line.startswith("G1 Z"):
            z = float(line.split()[1][1:])
        if line.startswith("G0 X"):
            g0.append(z)
        if line.startswith("G1 X"):
            assert z == cfg.z.draw_mm                        # dispenses at drawing height
    # park is outside the pan: the moves from and to it go over the pan wall ...
    assert g0[0] == g0[-1] == cfg.z.clear_mm > cfg.pan.wall_height_mm
    assert all(z == cfg.z.travel_mm for z in g0[1:-1])   # ... the rest never travel with the nozzle down


def test_default_config_is_the_prototype(cfg):
    """config.py defaults == config/machine.json == the CAD's travel (with the batter carriage), park and pan."""
    from pancakebot.config import MachineConfig
    assert MachineConfig.load().to_dict() == cfg.to_dict()
    assert cfg.workspace_mm == (175.0, 288.0) and cfg.pancake_center_mm == (85.0, 145.0)   # Y measured on the robot
    assert cfg.park_mm == (0.0, 0.0) and cfg.pan.rim_diameter_mm == 254.0
    assert not cfg.z.enabled and cfg.z.draw_mm == 60.0      # no Z, nozzle ~5-7 cm over the pan
    # the biggest pancake fits the travel with the pan where the CAD has it
    d, _ = compose(DesignSpec(text_lines=["HI"], diameter_mm=cfg.max_diameter_mm), cfg)
    job = plan(d, cfg, Learner(path=None))
    for li in range(len(job.layers)):
        layer_program(job, li, cfg)


def test_dispenser_on_z_is_rejected(cfg):
    import pytest
    cfg.z.enabled = True                                    # Z is the nozzle lift when there is one
    cfg.gcode.extruder_axis = "Z"
    d, _ = compose(DesignSpec(text_lines=["HI"]), cfg)
    with pytest.raises(ValueError):
        layer_program(plan(d, cfg, Learner(path=None)), 0, cfg)


def test_trajectory_respects_feed_and_corners(cfg):
    moves = GcodeParser(cfg).parse(["G1 X0 Y0 F1200", "G1 X50 Y0 Z1 F1200", "G1 X50 Y50 Z2"])   # pump on Z
    tr = trajectory(moves, cfg.accel_mm_s2, dt=0.005)
    v = np.hypot(np.diff(tr["x"]), np.diff(tr["y"])) / np.diff(tr["t"])
    assert v.max() <= 20.0 + 1e-6                     # feed limit (1200 mm/min)
    corner = np.argmin(np.hypot(tr["x"] - 50, tr["y"]))
    assert v[corner - 1] < 15                          # slows down for the 90 degree corner
    assert np.isclose(tr["e"][-1], 2.0)


def test_gcode_refuses_moves_outside_workspace(cfg):
    import pytest

    from pancakebot.gcode import WorkspaceError
    d, _ = compose(DesignSpec(text_lines=["HI"]), cfg)
    job = plan(d.translated(250.0, 0.0), cfg, Learner(path=None))      # pan far off to one side
    with pytest.raises(WorkspaceError):
        layer_program(job, 0, cfg)


def test_title_cannot_inject_gcode(cfg):
    d, _ = compose(DesignSpec(text_lines=["HI"], title="GO!\n$RST=*\nG0 X999"), cfg)
    lines = full_program(plan(d, cfg, Learner(path=None)), cfg)
    assert "$RST=*" not in lines and "!" not in lines[0]


def test_trajectory_reports_nozzle_height(cfg):
    """With a Z unit the 3D view animates the lift: down to draw height to pipe, up for every travel."""
    cfg.z.enabled, cfg.z.draw_mm = True, 2.0
    cfg.gcode.extruder_axis = "A"                   # the lift takes Z, so the pump moves to A
    moves = GcodeParser(cfg).parse(["G1 Z8 F600", "G0 X10 Y0", "G1 Z2 F600", "G1 X40 Y0 A1 F1200", "G1 Z8 F600"])
    tr = trajectory(moves, cfg.accel_mm_s2, dt=0.01)
    assert len(tr["z"]) == len(tr["t"])
    piping = np.diff(tr["e"], prepend=0) > 0
    assert np.allclose(tr["z"][piping], 2.0)           # nozzle down while dispensing
    assert np.isclose(tr["z"][0], cfg.z.clear_mm)      # starts parked, lifted over the pan wall
    assert np.isclose(tr["z"][-1], 8.0) and tr["z"][np.argmax(tr["z"] <= 8.0 + 1e-9):].max() <= 8.0 + 1e-9
    lift = (tr["z"] > 2.0 + 1e-6) & (tr["z"] < 8.0 - 1e-6)
    assert lift.any()                                  # the lift is interpolated, not a jump
