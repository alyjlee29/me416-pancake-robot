"""A GRBL 1.1 / FluidNC emulator.

Lets the real streaming code, the HIL loop and the HMI be tested with no
hardware. Two links:
  * USB-like: a pseudo-terminal (e.g. /dev/ttys012)
  * Wi-Fi-like (network=True): a TCP server on localhost, like FluidNC's
    Telnet port on the ESP32 -> connect to "socket://127.0.0.1:<port>"
It speaks the GRBL protocol (ok/error acks, 15-block planner buffer, '?'
status reports with MPos/WCO, '!' / ctrl-x) and moves a virtual carriage in
real time (optionally sped up).
"""
from __future__ import annotations

import collections
import os
import queue
import select
import socket
import threading
import time

import numpy as np

from ..config import MachineConfig
from ..sim.motion import GcodeParser, trajectory

PLANNER_BLOCKS = 15


class FakeGrbl:
    def __init__(self, cfg: MachineConfig, speedup: float = 1.0, network: bool = False):
        if cfg.gcode.dialect != "grbl":
            raise ValueError("FakeGrbl needs cfg.gcode.dialect == 'grbl'")
        self.cfg = cfg
        self.speedup = speedup
        self.network = network
        self.conn = None
        if network:
            self.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            self.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self.listener.bind(("127.0.0.1", 0))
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
        """Report axes like FluidNC: X,Y,Z,A when the dispenser is on A."""
        if self.cfg.gcode.extruder_axis == "Z":
            return f"{v[0]:.3f},{v[1]:.3f},{v[2]:.5f}"
        z = self.parser.z if v is self.pos else 0.0
        return f"{v[0]:.3f},{v[1]:.3f},{z:.3f},{v[2]:.5f}"

    def _status(self):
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
                    self._write("\r\nGrbl 3.9 [FluidNC emulator]\r\n")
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
                    pass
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

    def _reset(self):
        self.pending.clear()
        while not self.blocks.empty():
            self.blocks.get_nowait()
            with self._ilock:
                self.inflight -= 1
        self._write("\r\nGrbl 1.1h ['$' for help]\r\n")

    def _line(self, line: str):
        self.lines_received += 1
        u = line.upper()
        if u.startswith("$X") or u.startswith("$$") or u == "$":
            self._write("ok\r\n")
            return
        if u.startswith("$H"):
            u = "G28"
        moves = self.parser.parse([u])
        if "G92" in u:                   # work coords now = parser.pos at this machine position
            self.wco = self.plan_mpos - self.parser.pos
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
            tr = trajectory([mv], self.cfg.accel_mm_s2, dt=0.01)
            t0 = time.time()
            self.feed = mv.feed
            for t, x, y, e in zip(tr["t"], tr["x"], tr["y"], tr["e"]):
                target = t0 + t / self.speedup
                d = target - time.time()
                if d > 0:
                    time.sleep(d)
                self.pos = np.array([x, y, e])
            self.feed = 0.0
            with self._ilock:
                self.inflight -= 1
            self.busy = not self.blocks.empty()
