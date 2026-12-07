"""Real robot backend: stream G-code over a USB cable to the MKS Gen L board running
grbl-Mega-5X, and grab frames from the USB webcam on the laptop.

`port` is the board's serial port: "/dev/cu.usbserial-110" (Mac), "/dev/ttyUSB0"
(Linux) or "COM3" (Windows). A "socket://127.0.0.1:2323" address reaches the GRBL
emulator over TCP instead (scripts/fake_arduino.py --tcp, for Windows, which has no
pseudo-terminals); pyserial gives it the same API as a serial port.

Protocol: send one line, wait for "ok" (GRBL/Marlin ack a line once it is in
the planner buffer, so motion stays continuous). A reader thread separates
acks from GRBL '<...>' status reports, which HIL uses for live positions.

Opening the port resets the board, so connect() waits for GRBL's start-up
banner before it sends anything. It then checks that GRBL was built for this
robot (`$I`: axes and build options) and that its settings match machine.json (`$$`).

What the board owns (GRBL settings: firmware/grbl/settings.txt, written by
scripts/grbl_settings.py): homing, soft limits, refusing to move until homed,
and the Stop / Start / E-stop buttons on the robot. So this class never
unlocks the controller with $X: it homes before the first move, waits for as
long as someone has paused the robot with its Stop button, and ends the job
with a plain-language message when the controller raises an alarm.
"""
from __future__ import annotations

import queue
import re
import threading
import time
from urllib.parse import urlsplit

import numpy as np

from ..config import MachineConfig
from . import grbl
from .base import Machine

STATUS = re.compile(r"<([A-Za-z]+)(?::\d+)?[|,](.*)>")     # "<Hold:0|...>" -> state "Hold"
PAUSED = ("Hold", "Door")       # Stop button (feed hold) or safety door: Start resumes the job

# GRBL alarm codes, in words an operator can act on
ALARMS = {
    "1": "a limit switch was hit",
    "2": "a move was outside the machine's travel, so the controller refused it (soft limit)",
    "3": "it was reset while moving, so it no longer knows where it is",
    "6": "homing was interrupted",
    "8": "homing failed: a limit switch stayed pressed after backing off",
    "9": "homing failed: a limit switch was not found",
}


def explain(reply: str) -> str:
    """Controller reply -> message for the UI."""
    code = reply.split(":", 1)[1].strip() if ":" in reply else ""
    if reply.startswith("ALARM"):
        why = ALARMS.get(code, f"alarm {code}" if code else "an alarm (emergency stop?)")
        return f"the robot stopped: {why}. Check the robot; it homes again before the next move"
    if reply.startswith("error") and code == "9":
        return "the robot is locked until it homes"
    if reply.startswith("error") and code == "20":
        return "GRBL doesn't understand a word in this line (an axis letter this build doesn't have?)"
    return f"controller replied '{reply}'"


# USB vendor ids of Arduino boards and of USB-serial chips (the MKS Gen L has a CH340)
ARDUINO_USB_VIDS = {0x2341, 0x2A03, 0x1A86, 0x0403, 0x10C4}    # Arduino, Arduino.org, CH340, FTDI, CP210x


def list_ports() -> list[dict]:
    """Serial ports on this computer, controller-board-like ones first."""
    try:
        from serial.tools import list_ports as lp
    except ImportError:
        return []
    out = []
    for p in lp.comports():
        arduino = p.vid in ARDUINO_USB_VIDS
        out.append({"device": p.device, "description": p.description or "", "arduino": arduino})
    return sorted(out, key=lambda d: (not d["arduino"], d["device"]))


def find_arduino() -> str:
    """The board's port if exactly one controller-like board is plugged in, else ""."""
    found = [p["device"] for p in list_ports() if p["arduino"]]
    return found[0] if len(found) == 1 else ""


class SerialError(RuntimeError):
    pass


class SerialMachine(Machine):
    kind = "hardware"

    def __init__(self, cfg: MachineConfig, port: str | None = None, camera_index: int | None = None,
                 ack_timeout: float = 30.0, boot_s: float = 2.5):
        self.cfg = cfg
        self.port = port or cfg.gcode.port
        self.camera_index = cfg.camera.index if camera_index is None else camera_index
        self.ack_timeout = ack_timeout
        self.ser = None
        self.cap = None
        self._acks: queue.Queue = queue.Queue()
        self._reader = None
        self._alive = False
        self._wlock = threading.Lock()
        self.state = "Disconnected"
        self.status_seq = 0              # increments on every status report
        self.mpos = np.zeros(3)
        self.wco = np.zeros(3)
        self.status_cb = None            # called with (t, state, wpos) on every status report
        self.log: list[str] = []
        self.homed = False               # position known: homed since connecting / the last alarm or stop
        self.stopped = False             # the HMI's Stop was pressed: end the current program quietly
        self.last_alarm = ""
        self.idle_timeout = 600.0        # max wait for a program to finish (a paused robot never times out)
        self.boot_s = boot_s             # the board restarts when the port opens: GRBL's banner comes ~1-2 s later
        self._banner = threading.Event()
        self.firmware = ""               # GRBL's `$I` version line
        self.axes = ""                   # grbl-Mega-5X's `$I` [AXS:5:XYYAZ] letters, in status-report order
        self.build_options = None        # letters of GRBL's `$I` [OPT:...] line
        self.grbl_settings: dict[int, float] = {}
        self.warnings: list[str] = []

    # ------------------------------------------------------------ connection
    def connect(self):
        import serial
        if not self.port:
            raise SerialError("no USB port: plug in the MKS board and pick its port "
                              "(e.g. /dev/cu.usbserial-110 or COM3), or set gcode.port in config/machine.json")
        url = emulator_url(self.port)
        if url and url.startswith("socket://") and urlsplit(url).hostname not in ("127.0.0.1", "localhost", "::1"):
            raise SerialError("socket:// addresses are only for the GRBL emulator on this computer "
                              "(socket://127.0.0.1:<port>); the robot's MKS board is on a USB port")
        try:
            if url:
                self.ser = serial.serial_for_url(url, timeout=0.05)
            else:
                self.ser = serial.Serial(self.port, self.cfg.gcode.baudrate, timeout=0.05)
        except (serial.SerialException, OSError) as e:
            raise SerialError(f"could not open {self.port}: {e}. Is the MKS board plugged in, and is no other program "
                              "(Arduino IDE serial monitor, a G-code sender, another copy of this app) using it?") from e
        self.is_emulator = bool(url)
        self._alive = True
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self.homed = self.stopped = False
        if self.cfg.gcode.dialect == "grbl":
            try:
                self._wait_for_grbl()
                self._check_grbl()
            except SerialError:
                self.close()
                raise
            # No $X here: GRBL (homing lock) stays locked after power-up until it homes, and the first
            # program homes it (ensure_homed). Unlocking would let it draw from wherever it stopped.
            self.realtime(b"?")
            time.sleep(0.2)
        else:
            time.sleep(2.0)                # Marlin resets on connect
            self._drain_acks()
        if self.status_seq == 0:
            self.state = "Idle"

    def _wait_for_grbl(self):
        """Opening the port resets the board, and GRBL prints "Grbl 1.2i ['$' for help]" once it
        has started. Bytes sent before then are lost, so wait for that banner. A board that didn't
        restart (or the emulator) gets a soft reset (ctrl-x), which prints the banner too and keeps
        GRBL's homing lock."""
        if not self._banner.wait(self.boot_s):
            self.realtime(b"\x18")
            if not self._banner.wait(2.0):
                raise SerialError(f"no answer from GRBL on {self.port}. Is this the MKS board's port, and is GRBL "
                                  f"flashed on it (firmware/grbl/README.md)? GRBL talks at "
                                  f"{self.cfg.gcode.baudrate} baud")
        time.sleep(0.1)
        self._drain_acks()

    def _check_grbl(self):
        """GRBL must be the Pancake Bot build before it moves, and its settings should match machine.json."""
        self.firmware, self.axes, self.build_options = "", "", None
        self.send("$I", timeout=5)                   # [VER:1.2i.20260521:] [AXS:5:XYYAZ] [OPT:...Z...,35,255,0] ok
        if self.axes != grbl.AXES:                   # always: on another layout pump moves turn a Y motor
            raise SerialError(grbl.wrong_axes(self.axes))
        if self.cfg.gcode.home_cmd:                  # fail closed: only home a build known to be safe
            if self.build_options is None:
                raise SerialError(grbl.UNKNOWN_BUILD)
            if grbl.ORIGIN_BUILD_OPTION not in self.build_options:
                raise SerialError(grbl.STOCK_BUILD)
        self.grbl_settings = {}
        self.send("$$", timeout=5)                   # $0=10 ... $134=0.000 ok
        self.warnings = []
        msg = grbl.mismatch_message(grbl.differences(self.cfg, self.grbl_settings), self.port)
        if msg:
            self.warnings.append(msg)

    def close(self):
        self._alive = False
        if self.ser:
            self.ser.close()
        if self.cap is not None:
            self.cap.release()

    def _drain_acks(self):
        while not self._acks.empty():
            self._acks.get_nowait()

    def _read_loop(self):
        buf = b""
        while self._alive:
            try:
                chunk = self.ser.read(256)
            except Exception:
                break
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                self._handle(line.decode(errors="replace").strip())

    def _handle(self, line: str):
        if not line:
            return
        m = STATUS.match(line)
        if m:
            self._parse_status(m.group(1), m.group(2))
            return
        if line.startswith("Grbl "):                         # start-up banner (power-up or reset)
            self._banner.set()
        elif line.startswith("[VER:"):
            self.firmware = line.strip("[]")
        elif line.startswith("[AXS:"):
            self.axes = line.strip("[]").split(":")[-1]
        elif line.startswith("[OPT:"):
            self.build_options = line[5:].split(",")[0]
        elif line.startswith("$"):
            kv = grbl.parse_setting(line)
            if kv:
                self.grbl_settings[kv[0]] = kv[1]
        if line.startswith("ALARM"):
            self.last_alarm = line
            self.homed = False
        if line.startswith("ok") or line.startswith("error") or line.startswith("ALARM"):
            self._acks.put(line)
        elif line.startswith("X:") and "Count" in line:       # Marlin M114 / M154 auto-report
            vals = dict(re.findall(r"([XYZE]):(-?\d+\.?\d*)", line.split("Count")[0]))
            ax = "E"
            self.mpos = np.array([float(vals.get("X", 0)), float(vals.get("Y", 0)), float(vals.get(ax, 0))])
            if self.status_cb:
                self.status_cb(time.time(), self.state, self.mpos.copy(), self.mpos.copy())
        self.log.append(line)
        self.log = self.log[-200:]

    def _parse_status(self, state: str, rest: str):
        self.state = state
        self.status_seq += 1
        fields = dict(f.split(":", 1) for f in rest.split("|") if ":" in f)
        if "Emu" in fields:                      # our emulator announces its speed-up (real firmware never does)
            self.emulator_speedup = float(fields["Emu"])
        if "WCO" in fields:
            self.wco = self._xye(fields["WCO"])
        if "MPos" in fields:
            self.mpos = self._xye(fields["MPos"])
        elif "WPos" in fields:
            self.mpos = self._xye(fields["WPos"]) + self.wco
        if self.status_cb:
            self.status_cb(time.time(), state, self.mpos - self.wco, self.mpos.copy())

    def _xye(self, csv: str) -> np.ndarray:
        """A status-report position (one value per axis, in `$I` [AXS:] order) -> (x, y, pump)."""
        v = [float(x) for x in csv.split(",")]
        order = self.axes or "XYZ"

        def at(letter: str) -> float:
            i = order.find(letter)
            return v[i] if 0 <= i < len(v) else 0.0
        return np.array([at("X"), at("Y"), at(self.cfg.gcode.extruder_axis.upper())])

    # ------------------------------------------------------------ commands
    def send(self, line: str, timeout: float | None = None) -> str:
        line = line.split(";")[0].strip()
        if not line:
            return "ok"
        with self._wlock:
            self.ser.write((line + "\n").encode())
        try:
            ack = self._acks.get(timeout=timeout or self.ack_timeout)
        except queue.Empty:
            raise SerialError(f"no ack for '{line}' within {timeout or self.ack_timeout}s")
        if not ack.startswith("ok"):
            if ack.startswith("ALARM"):
                time.sleep(0.2)               # GRBL may still ack the refused line: don't let that
                self._drain_acks()            # stale "ok" answer the next command
            raise SerialError(f"{explain(ack)} (at '{line}')")
        return ack

    def realtime(self, ch: bytes):
        with self._wlock:
            self.ser.write(ch)

    @property
    def paused(self) -> bool:
        return self.state in PAUSED

    def wait_idle(self, timeout: float | None = None):
        """Block until the controller is Idle. While someone has paused the robot with its Stop
        button (feed hold) or an open safety door, wait as long as it takes: Start resumes.
        An alarm (emergency stop, limit switch, soft limit) ends the job with an error."""
        timeout = self.idle_timeout if timeout is None else timeout
        if self.cfg.gcode.dialect != "grbl":
            self.send("M400")
            return
        # only trust a report that was requested after this call started
        # (a stale "Idle" would let the camera fire while still moving)
        seq0 = self.status_seq
        deadline = time.time() + timeout
        while time.time() < deadline:
            self.realtime(b"?")
            time.sleep(0.05)
            if self.status_seq <= seq0 + 1:
                continue
            if self.state == "Idle":
                return
            if self.state == "Alarm":
                self.homed = False
                if self.stopped:                       # our own Stop reset it mid-move: expected
                    return
                self._drain_acks()
                raise SerialError(explain(self.last_alarm or "ALARM"))
            if self.paused:
                deadline = time.time() + timeout       # a person paused it: no time limit
        raise SerialError("timed out waiting for the robot to finish moving")

    def _recover(self):
        """After a limit alarm GRBL ignores every line, even $H, until it is reset (ctrl-x). The reset
        keeps it locked, so it still has to home (or be unlocked) afterwards."""
        self._drain_acks()
        if self.cfg.gcode.dialect != "grbl" or not self.last_alarm:
            return
        self._banner.clear()
        self.realtime(b"\x18")
        if not self._banner.wait(3.0):
            raise SerialError("GRBL didn't restart after a reset: unplug the MKS board's USB cable, plug it back in "
                              "and connect again")
        time.sleep(0.1)
        self._drain_acks()
        self.last_alarm = ""

    def home(self):
        """Home the axes (GRBL: X and both Y motors to the front-left switches; never the pump). This sets
        the G-code origin and turns on the controller's soft limits."""
        self._recover()
        self.send(self.cfg.gcode.home_cmd, timeout=max(self.ack_timeout, 180.0))
        self.wait_idle()
        self.homed = True

    def ensure_homed(self):
        """Home once before the first move after connecting, an alarm or a stop. With
        gcode.home_cmd = "" (no limit switches fitted yet) the controller is only unlocked and
        the gantry's current position is taken as the origin."""
        if self.homed:
            return
        if self.cfg.gcode.home_cmd:
            self.home()
            return
        if self.cfg.gcode.dialect == "grbl":
            self._recover()
            self.send("$X")
        self.homed = True

    def new_pancake(self):
        self.stopped = False

    def run_program(self, lines, progress=None):
        if self.stopped:
            return
        self.ensure_homed()
        n = len(lines)
        try:
            for i, line in enumerate(lines):
                if self.stopped:
                    return
                self.send(line)
                if progress and i % 25 == 0:
                    progress({"line": i, "of": n})
            self.wait_idle()
        except SerialError:
            if self.stopped:                  # lines refused after our own Stop: expected
                return
            raise

    def stop(self):
        if not self.ser:
            return
        self.stopped = True
        self.homed = False                    # a reset mid-move loses the position: home again next time
        if self.cfg.gcode.dialect == "grbl":
            self.realtime(b"!")
            time.sleep(0.1)
            self.realtime(b"\x18")
        else:
            self.ser.write(b"M410\n")

    # ------------------------------------------------------------ camera
    def capture(self):
        """A frame from the USB webcam over the pan (camera.index on this laptop)."""
        import cv2
        if self.cap is None:
            self.cap = cv2.VideoCapture(self.camera_index)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.camera.width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.camera.height)
        for _ in range(4):                     # flush stale buffered frames
            self.cap.read()
        ok, frame = self.cap.read()
        if not ok:
            self.cap.release()
            self.cap = None                    # try to open it again next time (webcam plugged in later)
            raise SerialError(f"webcam {self.camera_index} returned no picture. Is it plugged in, and is "
                              "camera.index right (python scripts/camera_check.py --list)? On a Mac, allow camera "
                              "access for your terminal app: System Settings > Privacy & Security > Camera")
        return frame

    def status(self):
        d = {"kind": self.kind, "port": self.port, "link": "tcp" if getattr(self, "is_emulator", False) else "usb",
             "state": self.state, "homed": self.homed, "paused": self.paused,
             "pos": np.round(self.mpos - self.wco, 2).tolist()}
        if self.firmware:
            d["firmware"] = self.firmware
        if self.warnings:
            d["warning"] = " ".join(self.warnings)
        return d


def emulator_url(address: str) -> str | None:
    """pyserial URL for the TCP emulator (socket://host:port), or None for a serial port."""
    a = address.strip()
    return a if a.startswith(("socket://", "loop://")) else None
