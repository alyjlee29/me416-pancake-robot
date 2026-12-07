"""Hardware-in-the-loop run: real controller (or the GRBL emulator) moves, the
batter + camera are simulated from the controller's reported positions.

  python scripts/hil_demo.py --fake                 # no hardware: GRBL emulator on a pty (25x speed)
  python scripts/hil_demo.py --port /dev/cu.usbserial-110 --pancakes 3
      (the robot's MKS board + GRBL with motors connected; NO batter needed. Run with the
       pump motor disconnected or the bottle empty.)
"""
import argparse
import sys
import time
from pathlib import Path

import cv2

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import ROOT, MachineConfig  # noqa: E402
from pancakebot.design.compose import compose  # noqa: E402
from pancakebot.design.spec import DesignSpec, IconSpec  # noqa: E402
from pancakebot.learning.learner import Learner  # noqa: E402
from pancakebot.machine.hil import HILMachine  # noqa: E402
from pancakebot.runner import Runner  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port")
    ap.add_argument("--fake", action="store_true")
    ap.add_argument("--pancakes", type=int, default=3)
    ap.add_argument("--speedup", type=float, default=25.0)
    a = ap.parse_args()
    cfg = MachineConfig.load()
    # HIL needs GRBL's real-time '?' position reports
    if cfg.gcode.dialect != "grbl":
        cfg.gcode.dialect, cfg.gcode.home_cmd = "grbl", "$H"
        cfg.gcode.extruder_axis = "A" if cfg.z.enabled else "Z"     # Z is the nozzle lift when there is one
    fake = None
    scale = 1.0
    if a.fake:
        from pancakebot.machine.fake_grbl import FakeGrbl
        fake = FakeGrbl(cfg, speedup=a.speedup).start()
        port, scale = fake.port, a.speedup
        cfg.layer_dwell_s = {k: v / 5 for k, v in cfg.layer_dwell_s.items()}
        print(f"GRBL emulator on {port} ({a.speedup:.0f}x speed)")
    elif a.port:
        port = a.port
    else:
        sys.exit("give --port or --fake")
    hil = HILMachine(cfg, port=port, time_scale=scale)
    hil.connect()
    hil.home()
    L = Learner(path=ROOT / "data" / "learned" / "params_hil.json")
    r = Runner(hil, cfg, L)
    design, _ = compose(DesignSpec(icons=[IconSpec(name="heart", size="large")], text_lines=[], pancake_shape="none",
                                   diameter_mm=120), cfg)
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    for k in range(a.pancakes):
        t = time.time()
        res = r.run(design, "class", on_event=lambda e: print("   ", e.get("stage"), e.get("layer", "")))
        print(f"pancake {k + 1}: {time.time() - t:.0f}s wall, {res.meas.summary()}")
        cv2.imwrite(str(out / f"hil_overlay_{k + 1}.jpg"), res.frames.get("overlay0"))
    hil.close()
    if fake:
        fake.close()


if __name__ == "__main__":
    main()
