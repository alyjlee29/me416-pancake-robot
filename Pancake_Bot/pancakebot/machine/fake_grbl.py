"""An emulator of the robot's MKS Gen L board running grbl-Mega-5X.

Lets the real streaming code, the HIL loop and the HMI be tested with no
hardware. Two links:
  * USB-like: a pseudo-terminal (e.g. /dev/ttys012), like the board's USB port
  * TCP (network=True): a server on localhost -> "socket://127.0.0.1:<port>",
    for Windows, which has no pseudo-terminals
It speaks the GRBL protocol (start-up banner, ok/error acks, 35-block planner
buffer, '?' status reports with MPos/WCO, '!' / '~' / ctrl-x, `$I` build info,
`$$` settings) and moves a virtual carriage in real time (optionally sped up).
Like the real build it has five axes, X Y Y A Z (grbl.AXES): status reports
carry five values, and a letter outside them is refused with error:20.

Like the real board with firmware/grbl/settings.txt, it starts locked until
$H (homing lock), refuses X/Y moves outside the workspace with ALARM:2 (soft
limits; the pump has none), and the robot's Stop / Start / E-stop buttons
(press()) pause, resume and reset it.
"""
from __future__ import annotations

import collections
import os
import queue
import re
import select
import socket
import threading
import time

import numpy as np

from ..config import MachineConfig
from ..sim.motion import GcodeParser, trajectory
from . import grbl

PLANNER_BLOCKS = 35
BANNER = "\r\nGrbl 1.2i ['$' for help]\r\n"


class FakeGrbl:
    def __init__(self, cfg: MachineConfig, speedup: float = 1.0, network: bool = False,
                 must_home: bool = True, soft_limits: bool = True, build_options: str | None = "VZ",
                 axes: str = grbl.AXES, settings: dict | None = None, tcp_port: int = 0):
        """build_options: GRBL's `$I` [OPT:] letters ("VZ" = the Pancake Bot build, "V" = no origin edit,
        None = GRBL 0.9, which prints no [OPT:] line).
        axes: grbl-Mega-5X's [AXS:] letters (grbl.AXES = the Pancake Bot build); "" = GRBL 1.1 (no [AXS:] line, XYZ).
        settings: the board's EEPROM ($N -> value); default = what scripts/grbl_settings.py writes."""
        if cfg.gcode.dialect != "grbl":
            raise ValueError("FakeGrbl needs cfg.gcode.dialect == 'grbl'")
        if cfg.gcode.extruder_axis.upper() != "Z":
            raise ValueError("the pump is grbl-Mega-5X's Z axis: set gcode.extruder_axis to Z")
        self.cfg = cfg
        self.speedup = speedup
        self.network = network
        self.alarm = must_home          # GRBL's homing lock: locked after power-up until $H (or $X)
        self.critical = False           # after a limit alarm: ignores every line until a reset (ctrl-x)
        self.soft_limits = soft_limits
        self.build_options = build_options
        self.axes = axes
        if settings is None:
            try:
                settings = {st.num: st.value for st in grbl.settings(cfg)}
            except ValueError:
                settings = {}
        self.settings = dict(settings)
        self.hold = False               # feed hold: Stop button or '!'
        self.gen = 0                    # bumped by a reset, to cancel the move in progress
        self.received: list[str] = []   # every line, for tests
        self.conn = None
        if network:
            self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind(("127.0.0.1", tcp_port))
            self.listener.listen(1)
            self.port = f"socket://127.0.0.1:{self.listener.getsockname()[1]}"
            self.master = self.slave = None
        else:
            import tty                  # Unix only; the network mode also works on Windows
            self.master, self.slave = os.openpty()
            tty.setraw(self.slave)
            tty.setraw(self.master)
            self.port = os.ttyname(self.slave)
        self.parser = GcodeParser(cfg)
        self.pos = np.zeros(3)          # carriage MACHINE position (x, y, extruder)
        self.wco = np.zeros(3)          # work coordinate offset (G92 changes this, not MPos)
        self.plan_mpos = np.zeros(3)    # machine position at the end of the queued blocks
        self.feed = 0.0
        self.blocks: queue.Queue = queue.Queue(maxsize=PLANNER_BLOCKS)
        self.busy = False
        self.inflight = 0               # blocks acked but not finished (planner + executing)
        self._ilock = threading.Lock()
        self.alive = False
        self.lines_received = 0

    def start(self):
        self.alive = True
        self.pending = collections.deque()          # serial RX buffer (complete lines)
        self._threads = [threading.Thread(target=f, daemon=True)
                         for f in (self._rx_loop, self._planner_loop, self._motion_loop)]
        for t in self._threads:
            t.start()
        return self

    def close(self):
        self.alive = False
        for t in self._threads:
            t.join(timeout=1.0)
        if self.network:
            for sk in (self.conn, self.listener):
                try:
                    sk and sk.close()
                except OSError:
                    pass
            return
        for fd in (self.master, self.slave):
            try:
                os.close(fd)
            except OSError:
                pass

    def _write(self, s: str):
        try:
            if self.network:
                if self.conn:
                    self.conn.sendall(s.encode())
            else:
                os.write(self.master, s.encode())
        except OSError:
            pass

    def _axes(self, v):
        """One value per axis in [AXS:] order: X, Y, the Y clone, A (no motor) and the pump on Z."""
        by_letter = {"X": v[0], "Y": v[1], "Z": v[2]}
        return ",".join(f"{by_letter.get(a, 0.0):.3f}" for a in (self.axes or "XYZ"))

    def press(self, button: str):
        """A physical button on the robot, wired to grbl-Mega-5X's control pins (RAMPS pin map)."""
        if button == "stop":            # Feed hold (A10)
            self.hold = not self.alarm
        elif button == "start":         # Cycle start (A11)
            self.hold = False
        elif button == "estop":         # Reset (A9): mid-move the position is lost -> ALARM:3
            self._reset()
        else:
            raise ValueError(button)

    def _status(self):
        if self.alarm:
            st = "Alarm"
        elif self.hold:
            st = "Hold:0"
        else:
            st = "Run" if self.inflight > 0 else "Idle"
        # "Emu" is not a real GRBL field: it tells HIL this controller runs sped up
        return (f"<{st}|MPos:{self._axes(self.pos)}|FS:{self.feed * 60:.0f},0"
                f"|WCO:{self._axes(self.wco)}|Emu:{self.speedup:g}>\r\n")

    def _read_chunk(self):
        """Wait (<=50 ms) for incoming bytes. Returns b'' if none, None if the link is gone."""
        if self.network:
            if self.conn is None:
                r, _, _ = select.select([self.listener], [], [], 0.05)
                if r:
                    self.conn, _ = self.listener.accept()
                    self._write(BANNER)
                return b""
            r, _, _ = select.select([self.conn], [], [], 0.05)
            if not r:
                return b""
            data = self.conn.recv(1024)
            if not data:                        # client hung up: wait for the next one
                self.conn.close()
                self.conn = None
                return b""
            return data
        r, _, _ = select.select([self.master], [], [], 0.05)
        if not r:
            return b""
        return os.read(self.master, 1024)

    def _rx_loop(self):
        """Like GRBL's serial ISR: real-time bytes are answered immediately,
        everything else is buffered as lines for the planner."""
        buf = b""
        while self.alive:
            try:
                data = self._read_chunk()
            except OSError:
                break
            if not data:
                continue
            for b in data:
                c = bytes([b])
                if c == b"?":
                    self._write(self._status())
                elif c == b"!":
                    self.press("stop")
                elif c == b"~":
                    self.press("start")
                elif c == b"\x18":
                    self._reset()
                elif c in (b"\n", b"\r"):
                    line = buf.decode(errors="replace").strip()
                    buf = b""
                    if line:
                        self.pending.append(line)
                else:
                    buf += c

    def _planner_loop(self):
        while self.alive:
            if self.pending:
                self._line(self.pending.popleft())
            else:
                time.sleep(0.002)

    def _halt(self) -> bool:
        """Drop every queued line and block. Returns whether it was moving."""
        moving = self.inflight > 0
        self.gen += 1
        self.pending.clear()
        while not self.blocks.empty():
            self.blocks.get_nowait()
            with self._ilock:
                self.inflight -= 1
        self.hold = False
        return moving

    def _reset(self):
        """ctrl-x (or the Abort/E-stop button): GRBL restarts. Mid-move the position is lost -> ALARM:3.
        It stays locked if it was (alarm), and a limit alarm's lock-out ends."""
        moving = self._halt()
        self.critical = False
        self._write(BANNER)
        if moving:
            self.alarm = True
            self._write("ALARM:3\r\n")

    def _limit_alarm(self, alarm: str):
        """Hard or soft limit: GRBL stops, reports the alarm, then ignores every line (no ok, no error)
        until it is reset."""
        self._halt()
        self.alarm = self.critical = True
        self._write(f"{alarm}\r\n[MSG:Reset to continue]\r\n")

    def _inside(self, p) -> bool:
        """GRBL's soft limits with the Pancake Bot build: 0..travel on X and Y; none on the pump ($134=0)."""
        W, H = self.cfg.workspace_mm
        return -1e-6 <= p[0] <= W + 1e-6 and -1e-6 <= p[1] <= H + 1e-6

    def _line(self, line: str):
        self.lines_received += 1
        self.received.append(line)
        if self.critical:                # waiting for a reset after a limit alarm
            return
        u = line.upper()
        if u.startswith("$H"):           # homing clears the lock; the carriage goes to the origin
            self.alarm = self.hold = False
            u = "G28"
        elif u.startswith("$X"):         # unlock without homing
            self.alarm = False
            self._write("ok\r\n")
            return
        elif u == "$I":                  # build info: version and compile-time options
            axs = f"[AXS:{len(self.axes)}:{self.axes}]\r\n" if self.axes else ""
            if self.build_options is None:                          # like GRBL 0.9: no [OPT:] line
                self._write(f"[0.9j.20160303:]\r\n{axs}ok\r\n")
            else:
                ver = "1.2i.20260521" if self.axes else "1.1h.20190825"
                self._write(f"[VER:{ver}:]\r\n{axs}[OPT:{self.build_options},{PLANNER_BLOCKS},255,0]\r\nok\r\n")
            return
        elif u == "$$":                  # settings, as stored in EEPROM
            self._write("".join(f"${n}={grbl.fmt(n, v)}\r\n" for n, v in sorted(self.settings.items())) + "ok\r\n")
            return
        elif u.startswith("$"):
            kv = grbl.parse_setting(u)
            if kv:
                n, v = kv
                if n == 20 and int(v) and not int(self.settings.get(22, 0)):
                    self._write("error:10\r\n")                     # soft limits need homing on
                    return
                self.settings[n] = v
                if n == 22 and not int(v):
                    self.settings[20] = 0.0                         # homing off forces soft limits off
            self._write("ok\r\n")
            return
        if self.alarm:
            self._write("error:9\r\n")   # G-code locked out during alarm
            return
        if set(re.findall(r"([ABC])\s*[-+.\d]", u)) - set(self.axes):   # not an axis of this build
            self._write("error:20\r\n")
            return
        moves = self.parser.parse([u])
        if "G92" in u:                   # work coords now = parser.pos at this machine position
            self.wco = self.plan_mpos - self.parser.pos
        if self.soft_limits and any(not self._inside(mv.p1 + self.wco) for mv in moves):
            self._limit_alarm("ALARM:2")  # the controller refuses the move and stops
            return
        for mv in moves:
            with self._ilock:
                self.inflight += 1
            mv.p0 = mv.p0 + self.wco     # parser speaks work coords; the carriage moves in machine coords
            mv.p1 = mv.p1 + self.wco
            self.plan_mpos = mv.p1.copy()
            while self.alive:            # planner full -> the ack is delayed, like GRBL
                try:
                    self.blocks.put(mv, timeout=0.05)
                    break
                except queue.Full:
                    continue
        self._write("ok\r\n")

    def _motion_loop(self):
        while self.alive:
            try:
                mv = self.blocks.get(timeout=0.05)
            except queue.Empty:
                self.busy = False
                continue
            self.busy = True
            gen = self.gen
            tr = trajectory([mv], self.cfg.accel_mm_s2, dt=0.01)
            t0 = time.time()
            self.feed = mv.feed
            for t, x, y, e in zip(tr["t"], tr["x"], tr["y"], tr["e"]):
                if self.hold:            # feed hold: stop here, carry on after Start
                    h0 = time.time()
                    while self.hold and self.alive and gen == self.gen:
                        time.sleep(0.005)
                    t0 += time.time() - h0
                if gen != self.gen:      # reset: abandon this move
                    break
                target = t0 + t / self.speedup
                d = target - time.time()
                if d > 0:
                    time.sleep(d)
                self.pos = np.array([x, y, e])
            self.feed = 0.0
            with self._ilock:
                self.inflight -= 1
            self.busy = not self.blocks.empty()
