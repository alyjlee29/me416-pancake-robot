"""Identify the batter flow (lag tau, steady width ratio) and the camera's width bias.

  python scripts/sysid.py --sim rev_g5                  # check against a known simulated plant
  python scripts/sysid.py --port /dev/cu.usbserial-110  # the robot's MKS board (batter loaded, webcam mounted)
  python scripts/sysid.py --port ... --caliper --save   # also caliper the cooked lines; write config/machine.json

Draws five 150 mm straight lines with learning off and fits the width rise at the start of each line.
--caliper asks for the cooked lines' width; with --sim the simulated batter is measured instead.
--save writes extruder.tau_s, extruder.steady_width_ratio (the learner's warm start) and, with a
caliper width, camera.width_bias_mm. Not dead_s: the step test can't see it (sysid.py docstring).
"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import MachineConfig  # noqa: E402
from pancakebot.learning.sysid import identify, run_step_test, steady_width_mm  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sim", help="plant preset: rev_g5 (the batter carriage's pump) | ideal")
    ap.add_argument("--port")
    ap.add_argument("--caliper", action="store_true", help="ask for the cooked lines' width (calipers)")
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
    res = run_step_test(m, cfg)
    est = identify(res.meas, cfg)
    print({k: round(v, 3) for k, v in est.items()})
    cam = steady_width_mm(res.meas.strokes)
    true = None
    if a.sim:
        from pancakebot.machine.sim_machine import true_lines
        true = steady_width_mm(true_lines(m, res.job))
    elif a.caliper:
        true = float(input(f"The camera reads the lines {cam:.2f} mm wide. Let them cook, then caliper the "
                           f"middle third of each line. Mean width (mm): "))
    bias, ratio = cfg.camera.width_bias_mm, est["steady_width_ratio"]
    if true is not None:                    # the camera's widths already had the old bias taken off
        bias += cam - true
        ratio -= (cam - true) / cfg.line_width_mm
        print(f"camera {cam:.2f} mm, lines {true:.2f} mm: camera.width_bias_mm = {bias:.3f}")
    print(f"steady width ratio {ratio:.3f}: the learner starts with a flow bias of {1 / ratio - 1:+.1%}")
    if a.save:
        cfg.extruder.tau_s = round(est["tau_s"], 3)
        cfg.extruder.steady_width_ratio = round(ratio, 3)
        if true is not None:
            cfg.camera.width_bias_mm = round(bias, 3)
        cfg.save()
        print("saved extruder.tau_s, extruder.steady_width_ratio"
              + (", camera.width_bias_mm" if true is not None else "") + " to config/machine.json")


if __name__ == "__main__":
    main()
