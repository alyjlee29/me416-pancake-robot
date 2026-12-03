"""What the ESP32 (FluidNC) owns, and how the Pi side works with it: homing before the first move,
soft limits, the robot's Stop / Start buttons, and the generated FluidNC config."""
import re
import threading
import time
from pathlib import Path

import numpy as np
import pytest

from pancakebot.config import MachineConfig
from pancakebot.machine.fake_grbl import FakeGrbl
from pancakebot.machine.fluidnc import render_config
from pancakebot.machine.serial_machine import STATUS, SerialError, SerialMachine

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def esp32(grbl_cfg):
    """Emulated ESP32 on the Wi-Fi-like link (works on every OS), locked until homed."""
    f = FakeGrbl(grbl_cfg, speedup=50, network=True).start()
    m = SerialMachine(grbl_cfg, port=f.port, ack_timeout=5)
    m.connect()
    yield f, m
    m.close()
    f.close()


def test_homes_before_the_first_move_instead_of_unlocking(esp32):
    f, m = esp32
    assert m.state == "Alarm" and not m.homed            # must_home: locked after power-up
    m.run_program(["G90", "G0 X20 Y10"])
    assert m.homed and m.state == "Idle" and np.allclose(m.mpos[:2], (20, 10), atol=0.01)
    sent = [s.upper() for s in f.received]
    assert "$X" not in sent and sent.index("$H") < sent.index("G0 X20 Y10")
    m.run_program(["G0 X5 Y5"])                           # homes only once
    assert sum(s.upper() == "$H" for s in f.received) == 1


def test_soft_limit_alarm_ends_the_job_and_rehomes_next_time(esp32):
    f, m = esp32
    with pytest.raises(SerialError, match="outside the machine's travel"):
        m.run_program(["G90", "G0 X300 Y10"])             # X travel is 225 mm
    assert not m.homed
    m.run_program(["G0 X10 Y10"])                         # homes again, then works
    assert m.homed and np.allclose(m.mpos[:2], (10, 10), atol=0.01)
    assert sum(s.upper() == "$H" for s in f.received) == 2


def test_stop_button_on_the_robot_pauses_without_timing_out(esp32):
    f, m = esp32
    m.idle_timeout = 0.5                                  # a paused robot must ignore this
    m.home()
    err = []
    t = threading.Thread(target=lambda: _run(m, ["G90", "G1 X200 Y200 F600"], err))
    t.start()
    time.sleep(0.15)
    f.press("stop")
    time.sleep(1.2)                                       # well past idle_timeout
    assert m.paused and m.status()["paused"] and t.is_alive()
    f.press("start")
    t.join(timeout=10)
    assert not t.is_alive() and not err and np.allclose(m.mpos[:2], (200, 200), atol=0.01)


def test_hmi_stop_ends_the_program_quietly_and_rehomes(esp32):
    f, m = esp32
    m.home()
    err = []
    t = threading.Thread(target=lambda: _run(m, ["G90", "G1 X200 Y200 F600", "G1 X10 Y10"], err))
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


# ------------------------------------------------------------ generated FluidNC config
def test_fluidnc_config_is_up_to_date_with_machine_json():
    assert (ROOT / "firmware" / "fluidnc" / "config.yaml").read_text() == render_config(MachineConfig.load()), \
        "firmware/fluidnc/config.yaml is stale: run python scripts/fluidnc_config.py"


def _block(text: str, axis: str) -> str:
    return re.search(rf"^  {axis}:\n(.*?)(?=^  [a-z]:\n|^\S)", text, re.S | re.M).group(1)


def test_fluidnc_config_owns_limits_homing_and_buttons():
    cfg = MachineConfig()
    y = render_config(cfg)
    W, H = cfg.workspace_mm
    x, yy, a = (_block(y, k) for k in "xyz")                              # Rev G5: no Z lift, pump on Z
    assert "\n  a:\n" not in y and "limit_" not in a                    # 3 axes; the pump has no switch
    assert f"max_travel_mm: {W:.3f}" in x and f"max_travel_mm: {H:.3f}" in yy
    assert all("soft_limits: true" in b for b in (x, yy)) and "soft_limits: false" in a
    assert yy.count("limit_neg_pin") == 2 and "motor1:" in yy             # one switch per Y motor: squaring
    assert "cycle: 1" in x and "cycle: 1" in yy                            # X and Y home together
    assert "cycle: 0" in a and "allow_single_axis: false" in a             # the pump never homes
    assert f"max_rate_mm_per_min: {cfg.travel_speed_mm_s * 60:.3f}" in x   # G0 speed = what the planner assumes
    for key in ("feed_hold_pin", "cycle_start_pin", "estop_pin", "digital0_pin", "must_home: true"):
        assert key in y


def test_fluidnc_config_with_a_z_lift():
    """A machine with a Z unit: Z homes up first (out of the pan), above the park height."""
    cfg = MachineConfig()
    cfg.z.enabled = True
    with pytest.raises(ValueError):                 # the lift needs Z, so the pump can't stay there
        render_config(cfg)
    cfg.gcode.extruder_axis = "A"
    y = render_config(cfg)
    x, yy, z, a = (_block(y, k) for k in "xyza")
    assert "soft_limits: true" in z and "cycle: 1" in z and "cycle: 2" in x and "cycle: 2" in yy
    assert "cycle: 0" in a and "soft_limits: false" in a
    z_top = float(re.search(r"mpos_mm: ([\d.]+)", z).group(1))
    assert z_top > cfg.z.clear_mm


def test_fluidnc_pump_limits_never_slow_down_drawing():
    cfg = MachineConfig()
    a = _block(render_config(cfg), cfg.gcode.extruder_axis.lower())
    rate = float(re.search(r"max_rate_mm_per_min: ([\d.]+)", a).group(1))
    acc = float(re.search(r"acceleration_mm_per_sec2: ([\d.]+)", a).group(1))
    per_mm = cfg.mm3_per_mm("fill") / cfg.extruder.mm3_per_unit * 1.5      # with a 1.5x learned flow boost
    assert rate >= per_mm * cfg.fill_speed_mm_s * 60
    assert acc / per_mm >= cfg.accel_mm_s2                                  # X/Y keep their acceleration
