"""One interface, three backends:
  SimMachine     - everything simulated (develop + train before hardware exists)
  HILMachine     - real motion controller/firmware in the loop, simulated batter + camera
  SerialMachine  - the real robot (G-code over USB serial + USB webcam)
"""
from __future__ import annotations

from abc import ABC, abstractmethod

import numpy as np


class Machine(ABC):
    kind = "base"

    def connect(self) -> None:
        pass

    def home(self) -> None:
        pass

    def new_pancake(self) -> None:
        """Called before every pancake (sim: clean griddle; real: operator wipes/oils it)."""

    @abstractmethod
    def run_program(self, lines: list[str], progress=None) -> None:
        """Execute G-code and block until all motion has finished."""

    def to_photo_spot(self) -> None:
        """Home if not yet homed, then park out of the camera's view (machine.park_mm)."""
        from ..gcode import park_program
        self.run_program(park_program(self.cfg))

    @abstractmethod
    def capture(self) -> np.ndarray:
        """BGR frame from the overhead camera."""

    def wait(self, seconds: float) -> None:
        import time
        time.sleep(max(0.0, seconds))

    def clock(self) -> float:
        import time
        return time.time()

    def status(self) -> dict:
        return {"kind": self.kind}

    def stop(self) -> None:
        pass

    def close(self) -> None:
        pass

    def served_preview(self, job) -> np.ndarray | None:
        return None
