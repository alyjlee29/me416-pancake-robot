"""Identify the batter flow dynamics (lag tau, dead time, steady width ratio).

  python scripts/sysid.py --sim rev_g5                 # check against a known simulated plant
  python scripts/sysid.py --port /dev/cu.usbserial-110 # the robot's MKS board (batter loaded, webcam mounted)
  python scripts/sysid.py --port ... --save            # write tau/dead into config/machine.json

Draws five 150 mm straight lines with learning off and fits the width rise at
the start of each line.
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import MachineConfig  # noqa: E402
from pancakebot.learning.learner import Learner  # noqa: E402
from pancakebot.learning.sysid import identify, step_test_design  # noqa: E402
from pancakebot.runner import Runner  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", help="plant preset: rev_g5 (the batter carriage's pump) | ideal")
    ap.add_argument("--port")
    ap.add_argument("--save", action="store_true")
    a = ap.parse_args()
    cfg = MachineConfig.load()
    if a.sim:
        from pancakebot.machine.sim_machine import SimMachine
        from pancakebot.sim.plant import PlantTruth
        tr = PlantTruth.preset(a.sim)
        m = SimMachine(cfg, tr)
        print(f"simulated truth: tau={tr.tau_s}s dead={tr.dead_s}s")
    elif a.port:
        from pancakebot.machine.serial_machine import SerialMachine
        m = SerialMachine(cfg, port=a.port)
        m.connect()
        m.home()
    else:
        sys.exit("give --sim PRESET or --port")
    res = Runner(m, cfg, Learner(path=None)).run(step_test_design(cfg), "off")
    est = identify(res.meas, cfg)
    print({k: round(v, 3) for k, v in est.items()})
    if a.save:
        cfg.extruder.tau_s = round(est["tau_s"], 3)
        cfg.extruder.dead_s = round(est["dead_s"], 3)
        cfg.save()
        print("saved extruder.tau_s / dead_s to config/machine.json")


if __name__ == "__main__":
    main()
