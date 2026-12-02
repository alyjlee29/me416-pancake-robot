"""Real robot backend: stream G-code to the controller over Wi-Fi (FluidNC's
Telnet port on the ESP32) or a USB cable, and grab frames from a Wi-Fi
snapshot camera (ESP32-CAM) or a USB webcam.

Address forms for `port`:
  "fluidnc.local", "192.168.4.1", "host:23", "socket://host:23"  -> Wi-Fi (TCP)
  "/dev/tty.usbserial-0001", "COM5"                               -> USB serial
pyserial's socket:// handler gives a TCP link the same API as a serial port,
so everything below (streaming, acks, '?' status for HIL) is shared.

Protocol: send one line, wait for "ok" (GRBL/Marlin ack a line once it is in
the planner buffer, so motion stays continuous). A reader thread separates
acks from GRBL '<...>' status reports, which HIL uses for live positions.

What the ESP32 owns (FluidNC config: firmware/fluidnc/config.yaml, made by
scripts/fluidnc_config.py): homing and squaring, soft limits, refusing to move
until homed, and the Stop / Start / E-stop buttons on the robot. So this class
never unlocks the controller with $X: it homes before the first move, waits for
as long as someone has paused the robot with its Stop button, and ends the job
with a plain-language message when the controller raises an alarm.
"""
from __future__ import annotations

import queue
import re
import threading
import time

import numpy as np

from ..config import MachineConfig
from .base import Machine

STATUS = re.compile(r"<([A-Za-z]+)(?::\d+)?[|,](.*)>")     # "<Hold:0|...>" -> state "Hold"
PAUSED = ("Hold", "Door")       # Stop button (feed hold) or safety door: Start resumes the job

# GRBL / FluidNC alarm codes, in words an operator can act on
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
    return f"controller replied '{reply}'"


class SerialError(RuntimeError):
    pass


class SerialMachine(Machine):
    kind = "hardware"

    def __init__(self, cfg: MachineConfig, port: str | None = None, camera_index: int | None = None,
                 ack_timeout: float = 30.0):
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

    # ------------------------------------------------------------ connection
    def connect(self):
        import serial
        if not self.port:
            raise SerialError("no machine address: set gcode.host (Wi-Fi) or gcode.port (USB) in the config")
        url = network_url(self.port, self.cfg.gcode.tcp_port)
        try:
            if url:
                self.ser = serial.serial_for_url(url, timeout=0.05)
            else:
                self.ser = serial.Serial(self.port, self.cfg.gcode.baudrate, timeout=0.05)
        except (serial.SerialException, OSError) as e:
            hint = (" - is the ESP32 powered and on the same Wi-Fi network as this computer? "
                    "Try its IP address instead of the .local name.") if url else ""
            raise SerialError(f"could not connect to {self.port}: {e}{hint}") from e
        self.is_network = bool(url)
        self._alive = True
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self.homed = self.stopped = False
        if self.cfg.gcode.dialect == "grbl":
            self.ser.write(b"\r\n\r\n")
            time.sleep(1.5)
            self._drain_acks()
            # No $X here: FluidNC (start: must_home) stays locked until it homes, and the first
            # program homes it (ensure_homed). Unlocking would let it draw from wherever it stopped.
            self.realtime(b"?")
            time.sleep(0.2)
        else:
            time.sleep(2.0)                # Marlin resets on connect
            self._drain_acks()
        if self.status_seq == 0:
            self.state = "Idle"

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
        ax_idx = {"Z": 2, "A": 3}.get(self.cfg.gcode.extruder_axis, 2)
        if "WCO" in fields:
            v = [float(x) for x in fields["WCO"].split(",")]
            self.wco = np.array([v[0], v[1], v[ax_idx] if len(v) > ax_idx else 0.0])
        if "MPos" in fields:
            v = [float(x) for x in fields["MPos"].split(",")]
            self.mpos = np.array([v[0], v[1], v[ax_idx] if len(v) > ax_idx else 0.0])
        elif "WPos" in fields:
            v = [float(x) for x in fields["WPos"].split(",")]
            self.mpos = np.array([v[0], v[1], v[ax_idx] if len(v) > ax_idx else 0.0]) + self.wco
        if self.status_cb:
            self.status_cb(time.time(), state, self.mpos - self.wco, self.mpos.copy())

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

    def home(self):
        """Home the axes (FluidNC: X/Y to the front-left stops, squaring Y; Z up first if fitted). This sets
        the G-code origin and turns on the controller's soft limits."""
        self._drain_acks()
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
            self._drain_acks()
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
        import cv2
        if self.cfg.camera.url:                     # Wi-Fi snapshot camera (e.g. ESP32-CAM /capture)
            import urllib.request
            try:
                with urllib.request.urlopen(self.cfg.camera.url, timeout=5) as r:
                    data = r.read()
            except OSError as e:
                raise SerialError(f"camera {self.cfg.camera.url} unreachable: {e}") from e
            frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
            if frame is None:
                raise SerialError(f"camera {self.cfg.camera.url} did not return a JPEG")
            return frame
        if self.cap is None:
            self.cap = cv2.VideoCapture(self.camera_index)
            self.cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.cfg.camera.width)
            self.cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.cfg.camera.height)
        for _ in range(4):                     # flush stale buffered frames
            self.cap.read()
        ok, frame = self.cap.read()
        if not ok:
            raise SerialError(f"camera {self.camera_index} returned no frame")
        return frame

    def status(self):
        return {"kind": self.kind, "port": self.port, "link": "wifi" if getattr(self, "is_network", False) else "usb",
                "state": self.state, "homed": self.homed, "paused": self.paused,
                "pos": np.round(self.mpos - self.wco, 2).tolist()}


def network_url(address: str, default_port: int = 23) -> str | None:
    """pyserial URL for a network controller, or None for a local serial device."""
    a = address.strip()
    if a.startswith("/dev/") or a.upper().startswith("COM") or a.startswith("loop://"):
        return None
    if a.startswith("socket://"):
        return a
    if a.startswith("tcp://"):
        a = a[len("tcp://"):]
    host, _, port = a.partition(":")
    return f"socket://{host}:{port or default_port}"
