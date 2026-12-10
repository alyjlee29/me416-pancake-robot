"""What the Arduino (grbl-Mega-5X) owns, and how the laptop works with it: waiting for GRBL to start,
refusing a stock or wrong-board GRBL build, checking and writing its settings, homing before the first move, soft
limits, the robot's Stop / Start / E-stop buttons, and the generated settings file."""
import importlib.util
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from pancakebot.config import MachineConfig
from pancakebot.machine import grbl
from pancakebot.machine.fake_grbl import FakeGrbl
from pancakebot.machine.serial_machine import STATUS, SerialError, SerialMachine

ROOT = Path(__file__).resolve().parent.parent


def _connect(f, cfg):
    m = SerialMachine(cfg, port=f.port, ack_timeout=5, boot_s=0.2)
    m.connect()
    return m


@pytest.fixture
def arduino(grbl_cfg):
    """Emulated Arduino over TCP (the same protocol as USB, and works on every OS), locked until homed."""
    f = FakeGrbl(grbl_cfg, speedup=50, network=True).start()
    m = _connect(f, grbl_cfg)
    yield f, m
    m.close()
    f.close()


def test_connect_reads_the_grbl_build_and_settings(arduino):
    f, m = arduino
    assert m.firmware.startswith("VER:1.2i") and m.axes == "XYZ" and grbl.ORIGIN_BUILD_OPTION in m.build_options
    assert m.grbl_settings[130] == 175.0 and m.warnings == [] and "warning" not in m.status()
    assert m.status()["link"] == "tcp" and m.state == "Alarm"          # GRBL's homing lock after power-up


def test_a_stock_grbl_build_is_refused_before_it_can_home(grbl_cfg):
    """Stock GRBL homes Z first, which is the pump, and puts the travel below zero."""
    f = FakeGrbl(grbl_cfg, network=True, build_options="V").start()
    try:
        with pytest.raises(SerialError, match="stock build"):
            _connect(f, grbl_cfg)
        assert "$H" not in [s.upper() for s in f.received]
        grbl_cfg.gcode.home_cmd = ""            # no limit switches yet: no homing, so any build will do
        _connect(f, grbl_cfg).close()
    finally:
        f.close()


def test_an_unknown_build_is_refused_before_it_can_home(grbl_cfg):
    """GRBL 0.9 prints no [OPT:] line and homes Z (the pump) first: fail closed."""
    f = FakeGrbl(grbl_cfg, network=True, build_options=None).start()
    try:
        with pytest.raises(SerialError, match="didn't report its build options"):
            _connect(f, grbl_cfg)
        assert "$H" not in [s.upper() for s in f.received]
        grbl_cfg.gcode.home_cmd = ""
        _connect(f, grbl_cfg).close()
    finally:
        f.close()


def test_a_build_with_other_axes_is_refused_even_without_homing(grbl_cfg):
    """The old MKS build (XYYAZ) would send pump moves to a Y motor; GRBL 1.1 (no [AXS:] line) is XYZ."""
    grbl_cfg.gcode.home_cmd = ""
    f = FakeGrbl(grbl_cfg, network=True, axes="XYYAZ").start()
    try:
        with pytest.raises(SerialError, match="not X, Y, Z"):
            _connect(f, grbl_cfg)
    finally:
        f.close()
    f = FakeGrbl(grbl_cfg, network=True, axes="").start()
    try:
        _connect(f, grbl_cfg).close()
    finally:
        f.close()


def _settings_script():
    spec = importlib.util.spec_from_file_location("grbl_settings", ROOT / "scripts" / "grbl_settings.py")
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


def test_settings_that_differ_from_machine_json_are_reported_then_written(grbl_cfg):
    eeprom = {s.num: s.value for s in grbl.settings(grbl_cfg)}
    eeprom[130] = 200.0                          # GRBL's default X travel: soft limits would stop a pancake
    f = FakeGrbl(grbl_cfg, network=True, settings=eeprom).start()
    try:
        m = _connect(f, grbl_cfg)
        w = m.status()["warning"]
        assert "$130 (X travel) is 200.000, not 175.000" in w and "grbl_settings.py --apply" in w
        assert _settings_script().apply(m, grbl_cfg) == [] and f.settings[130] == 175.0
        m.close()
    finally:
        f.close()


def test_settings_apply_to_a_freshly_flashed_grbl(grbl_cfg):
    """A fresh GRBL has homing off ($22=0) and refuses soft limits ($20=1) until it is on."""
    eeprom = {s.num: s.value for s in grbl.settings(grbl_cfg)}
    eeprom[20] = eeprom[22] = 0.0
    f = FakeGrbl(grbl_cfg, network=True, settings=eeprom).start()
    try:
        m = _connect(f, grbl_cfg)
        with pytest.raises(SerialError, match="error:10"):
            m.send("$20=1")
        assert _settings_script().apply(m, grbl_cfg) == [] and f.settings[20] == f.settings[22] == 1
        m.close()
    finally:
        f.close()


def test_homes_before_the_first_move_instead_of_unlocking(arduino):
    f, m = arduino
    assert m.state == "Alarm" and not m.homed            # homing lock: locked after power-up
    m.run_program(["G90", "G0 X20 Y10"])
    assert m.homed and m.state == "Idle" and np.allclose(m.mpos[:2], (20, 10), atol=0.01)
    sent = [s.upper() for s in f.received]
    assert "$X" not in sent and sent.index("$H") < sent.index("G0 X20 Y10")
    m.run_program(["G0 X5 Y5"])                           # homes only once
    assert sum(s.upper() == "$H" for s in f.received) == 1


def test_soft_limit_alarm_ends_the_job_and_rehomes_next_time(arduino):
    """After a limit alarm GRBL ignores everything, even $H, until it is reset: the app resets it first."""
    f, m = arduino
    with pytest.raises(SerialError, match="outside the machine's travel"):
        m.run_program(["G90", "G0 X300 Y10"])             # X travel is 175 mm
    assert not m.homed and f.critical
    m.run_program(["G0 X10 Y10"])                         # resets, homes again, then works
    assert m.homed and np.allclose(m.mpos[:2], (10, 10), atol=0.01)
    assert sum(s.upper() == "$H" for s in f.received) == 2


def test_the_build_has_no_a_axis(arduino):
    f, m = arduino
    with pytest.raises(SerialError, match="only X, Y and Z"):
        m.run_program(["G90", "G1 X10 A1 F600"])


def test_stop_button_on_the_robot_pauses_without_timing_out(arduino):
    f, m = arduino
    m.idle_timeout = 1.0                                  # a paused robot must ignore this (the rest of
    m.home()                                              # the move after Start takes ~0.4 s)
    err = []
    t = threading.Thread(target=lambda: _run(m, ["G90", "G1 X150 Y200 F600"], err))
    t.start()
    time.sleep(0.15)
    f.press("stop")
    time.sleep(2.0)                                       # well past idle_timeout
    assert m.paused and m.status()["paused"] and t.is_alive()
    f.press("start")
    t.join(timeout=10)
    assert not t.is_alive() and not err and np.allclose(m.mpos[:2], (150, 200), atol=0.01)


def test_estop_mid_move_ends_the_job_and_rehomes(arduino):
    """The E-stop on the shield's Abort pin resets GRBL: mid-move the position is lost."""
    f, m = arduino
    m.home()
    err = []
    t = threading.Thread(target=lambda: _run(m, ["G90", "G1 X150 Y200 F600"], err))
    t.start()
    time.sleep(0.15)
    f.press("estop")
    t.join(timeout=5)
    assert not t.is_alive() and err and "reset while moving" in str(err[0]) and not m.homed
    m.run_program(["G0 X3 Y4"])
    assert m.homed and np.allclose(m.mpos[:2], (3, 4), atol=0.01)


def test_hmi_stop_ends_the_program_quietly_and_rehomes(arduino):
    f, m = arduino
    m.home()
    err = []
    t = threading.Thread(target=lambda: _run(m, ["G90", "G1 X150 Y200 F600", "G1 X10 Y10"], err))
    t.start()
    time.sleep(0.15)
    m.stop()
    t.join(timeout=5)
    assert not t.is_alive() and not err and not m.homed
    m.new_pancake()
    m.run_program(["G0 X3 Y4"])
    assert np.allclose(m.mpos[:2], (3, 4), atol=0.01)


def test_status_with_substate_is_parsed():
    assert STATUS.match("<Hold:0|MPos:1.000,2.000,0.000|FS:0,0>").group(1) == "Hold"
    assert STATUS.match("<Idle|MPos:1.000,2.000,0.000>").group(1) == "Idle"


def _run(m, lines, err):
    try:
        m.run_program(lines)
    except Exception as e:          # noqa: BLE001 - reported to the test
        err.append(e)


# ------------------------------------------------------------ generated GRBL settings
def test_grbl_settings_file_is_up_to_date_with_machine_json():
    assert (ROOT / "firmware" / "grbl" / "settings.txt").read_text() == grbl.render(MachineConfig.load()), \
        "firmware/grbl/settings.txt is stale: run python scripts/grbl_settings.py"


def test_grbl_settings_own_limits_homing_and_travel():
    cfg = MachineConfig()
    s = {x.num: x.value for x in grbl.settings(cfg)}
    W, H = cfg.workspace_mm
    assert (s[130], s[131]) == (W, H) and s[20] == 1 and s[22] == 1     # soft limits on the travel, homing
    assert s[23] & 3 == 3                                                # X and Y home toward the front-left
    assert s[23] & 4 and s[132] > 1000                                   # the pump never meets a soft limit
    assert s[110] == s[111] == cfg.travel_speed_mm_s * 60                # G0 speed = what the planner assumes
    assert s[1] == 255                                                   # motors stay powered
    from pancakebot.sim.motion import JUNCTION_DEVIATION_MM
    assert s[11] == JUNCTION_DEVIATION_MM                                # corners like the simulator
    cfg.gcode.home_cmd = ""                                              # bring-up before the switches
    s = {x.num: x.value for x in grbl.settings(cfg)}
    assert s[20] == s[22] == 0                                           # GRBL refuses soft limits without homing


def test_grbl_settings_refuse_what_the_build_cannot_do():
    cfg = MachineConfig()
    cfg.gcode.extruder_axis = "A"
    with pytest.raises(ValueError, match="only X, Y and Z"):
        grbl.settings(cfg)
    cfg = MachineConfig()
    cfg.z.enabled = True
    with pytest.raises(ValueError, match="nozzle lift"):
        grbl.settings(cfg)


def test_grbl_pump_limits_never_slow_down_drawing():
    cfg = MachineConfig()
    s = {x.num: x.value for x in grbl.settings(cfg)}
    per_mm = cfg.mm3_per_mm("fill") / cfg.extruder.mm3_per_unit * 1.5      # with a 1.5x learned flow boost
    assert s[112] >= per_mm * cfg.fill_speed_mm_s * 60
    assert s[122] / per_mm >= cfg.accel_mm_s2                              # X/Y keep their acceleration
    assert s[112] * cfg.gcode.pump_steps_per_unit / 60 >= cfg.gcode.pump_max_steps_s - 0.01   # jogs reach the tested speed


def test_x_has_its_own_steps_per_mm():
    cfg = MachineConfig()
    cfg.gcode.x_steps_per_mm, cfg.gcode.y_steps_per_mm = 40.0, 80.0      # e.g. X's driver at 1/8, Y's at 1/16
    s = {x.num: float(x.text) for x in grbl.settings(cfg)}
    assert (s[100], s[101]) == (40.0, 80.0) and s[102] == cfg.gcode.pump_steps_per_unit


def test_settings_are_compared_the_way_grbl_prints_them():
    cfg = MachineConfig()
    actual = {x.num: float(x.text) for x in grbl.settings(cfg)}           # what `$$` reads back
    assert grbl.differences(cfg, actual) == []
    actual[3] = 5.0
    assert grbl.differences(cfg, actual) == [f"$3 (direction invert) is 5, not {cfg.gcode.dir_invert_mask}"]
    assert grbl.parse_setting("$100=80.000") == (100, 80.0) and grbl.parse_setting("ok") is None


def test_the_first_photo_waits_for_homing_and_park(arduino):
    """Photos are compared with the empty-pan photo, so the gantry must already be homed and parked for that one."""
    f, m = arduino
    assert not m.homed
    m.to_photo_spot()
    assert m.homed and np.allclose(m.mpos[:2], m.cfg.park_mm, atol=0.01)
    sent = [s.upper() for s in f.received]
    assert sent.index("$H") < max(i for i, s in enumerate(sent) if s.startswith("G0"))
