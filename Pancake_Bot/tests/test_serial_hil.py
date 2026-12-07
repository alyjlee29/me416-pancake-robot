import numpy as np
import pytest

from pancakebot.config import MachineConfig
from pancakebot.design.compose import compose
from pancakebot.design.spec import DesignSpec, IconSpec
from pancakebot.learning.learner import Learner
from pancakebot.machine.fake_grbl import FakeGrbl
from pancakebot.machine.hil import HILMachine, unwrap_extruder
from pancakebot.machine.serial_machine import SerialMachine
from pancakebot.runner import Runner


@pytest.fixture
def fake(grbl_cfg):
    import os
    if not hasattr(os, "openpty"):
        pytest.skip("USB-like emulator needs a Unix pseudo-terminal (the TCP emulator tests still run)")
    f = FakeGrbl(grbl_cfg, speedup=50).start()
    yield f
    f.close()


def test_stream_and_status(grbl_cfg, fake):
    """Over a pseudo-terminal, like the board's USB port. It doesn't restart when the port opens
    (the MKS board does), so the app gets GRBL's banner with a soft reset."""
    m = SerialMachine(grbl_cfg, port=fake.port, ack_timeout=5, boot_s=0.2)
    m.connect()
    assert m.firmware and m.status()["link"] == "usb" and not m.warnings
    m.home()
    m.run_program(["G90", "G92 Z0", "G1 X20 Y10 Z0.5 F1200", "G0 X5 Y5"])
    assert m.state == "Idle" and np.allclose(m.mpos[:2], (5, 5), atol=0.01)
    m.close()


def test_g92_changes_wco_not_machine_position(grbl_cfg, fake):
    """Regression: re-zeroing the extruder must not look like a huge retraction."""
    m = SerialMachine(grbl_cfg, port=fake.port, ack_timeout=5, boot_s=0.2)
    m.connect()
    m.run_program(["G1 X1 Z0.7 F600", "G92 Z0", "G1 X2 Z0.1 F600"])          # pump on Z
    m.realtime(b"?")
    import time
    time.sleep(0.2)
    assert np.isclose(m.mpos[2], 0.8, atol=1e-3) and np.isclose(m.wco[2], 0.7, atol=1e-3)
    m.close()


def test_hil_trial_learns(grbl_cfg, fake):
    hil = HILMachine(grbl_cfg, port=fake.port, time_scale=50, boot_s=0.2)
    hil.connect()
    hil.home()
    d, _ = compose(DesignSpec(icons=[IconSpec(name="heart", size="medium")], pancake_shape="none",
                              diameter_mm=110), grbl_cfg)
    r = Runner(hil, grbl_cfg, Learner(path=None))
    res = [r.run(d, "class") for _ in range(2)]
    s = [x.meas for x in res]
    # the HMI's 3D replay also works from the HIL log (nozzle height isn't logged: it comes from the config)
    from pancakebot.hmi.motion import run_motion
    m = run_motion(hil, res[-1].job, grbl_cfg, res[-1].pan)
    hil.close()
    assert m["source"] == "run" and m["z_estimated"] and m["batter"] is not None
    assert len(m["frames"]["t"]) > 10 and m["frames"]["q"] is not None
    assert len(m["layers"]) == len(res[-1].job.layers) and all(L["stroke_t"] for L in m["layers"])
    assert s[0].detail_f1 > 0.8 and s[1].detail_f1 >= s[0].detail_f1 - 0.02
    # dot calibration runs first (HIL auto-calibrates), so registration is already near zero
    assert all(np.linalg.norm(m.offset_mm) < 0.5 for m in s)


def test_unwrap_removes_marlin_style_resets(cfg):
    t = np.arange(0, 2, 0.05)
    e = np.r_[np.linspace(0, 0.3, 20), np.linspace(0, 0.3, 20)]       # logical E reset to 0 halfway
    u = unwrap_extruder(t, e, cfg)
    assert np.all(np.diff(u) >= -1e-9) and u[-1] > 0.55


def test_tcp_link_to_the_emulator(grbl_cfg):
    """Same streaming code over TCP, for the emulator on Windows (scripts/fake_arduino.py --tcp)."""
    f = FakeGrbl(grbl_cfg, speedup=50, network=True).start()
    try:
        m = SerialMachine(grbl_cfg, port=f.port, ack_timeout=5)
        m.connect()
        m.home()
        m.run_program(["G90", "G92 Z0", "G1 X30 Y20 Z0.3 F1200"])
        assert m.status()["link"] == "tcp" and np.allclose(m.mpos, (30, 20, 0.3), atol=0.01)
        m.close()
    finally:
        f.close()


def test_port_addresses():
    from pancakebot.machine.serial_machine import emulator_url
    assert emulator_url("socket://127.0.0.1:2323") == "socket://127.0.0.1:2323"
    for port in ("/dev/cu.usbserial-110", "/dev/ttyUSB0", "COM5"):
        assert emulator_url(port) is None          # a real serial port: the MKS board
    from pancakebot.machine.serial_machine import SerialError
    with pytest.raises(SerialError, match="only for the GRBL emulator"):
        SerialMachine(MachineConfig(), port="socket://example.com:23").connect()   # never a network host


def test_arduino_is_found_by_its_usb_id(monkeypatch):
    from types import SimpleNamespace

    import serial.tools.list_ports as lp

    from pancakebot.machine.serial_machine import find_arduino, list_ports
    ports = [SimpleNamespace(device="/dev/cu.Bluetooth-Incoming-Port", description="n/a", vid=None),
             SimpleNamespace(device="/dev/cu.usbserial-110", description="USB2.0-Serial", vid=0x1A86)]  # CH340
    monkeypatch.setattr(lp, "comports", lambda: ports)
    assert list_ports()[0]["device"] == "/dev/cu.usbserial-110" and find_arduino() == "/dev/cu.usbserial-110"
    ports.append(SimpleNamespace(device="/dev/cu.usbmodem1101", description="Arduino Uno", vid=0x2341))
    assert find_arduino() == ""                     # two boards: the user picks one
