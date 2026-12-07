"""Write a pancake as a G-code file (for the ME team's bring-up, or to run from
a G-code sender without the camera loop).

  python scripts/export_gcode.py --prompt "birthday pancake for Bob"
  python scripts/export_gcode.py --text "HI" --dry          # motion only, extruder never moves
  python scripts/export_gcode.py --shape star --dialect grbl --axis Z
  python scripts/export_gcode.py --square 100 --dry         # 100 mm square: check steps/mm with a ruler
"""
import argparse
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import ROOT, MachineConfig  # noqa: E402
from pancakebot.design.compose import compose  # noqa: E402
from pancakebot.design.spec import DesignSpec, IconSpec  # noqa: E402
from pancakebot.gcode import full_program  # noqa: E402
from pancakebot.geometry import Design, Layer, Stroke  # noqa: E402
from pancakebot.learning.learner import Learner  # noqa: E402
from pancakebot.planner import plan  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--prompt")
    g.add_argument("--text")
    g.add_argument("--shape")
    g.add_argument("--square", type=float, help="calibration square side (mm)")
    ap.add_argument("--diameter", type=float, default=150)
    ap.add_argument("--dialect", choices=["marlin", "grbl"])
    ap.add_argument("--axis", help="GRBL pump axis letter (Z on the robot's MKS board; A with a nozzle lift)")
    ap.add_argument("--dry", action="store_true", help="no extrusion (motion test)")
    ap.add_argument("--no-base", action="store_true", help="skip the pancake base fill")
    ap.add_argument("--learned", default="sim", help="which learned params to apply: sim|hil|hardware|none")
    ap.add_argument("-o", "--out")
    a = ap.parse_args()
    cfg = MachineConfig.load()
    if a.dialect:
        cfg.gcode.dialect = a.dialect
        if a.dialect == "grbl":
            cfg.gcode.extruder_axis = a.axis or "Z"
            cfg.gcode.home_cmd = "$H"
    shape = "none" if a.no_base else "circle"
    if a.square:
        c = np.asarray(cfg.pancake_center_mm)
        h = a.square / 2
        sq = Stroke(np.array([[-h, -h], [h, -h], [h, h], [-h, h]]) + c, closed=True)
        design = Design([Layer([sq], "dark")], "shape", a.square, tuple(c), f"{a.square:.0f} mm square")
    else:
        if a.prompt:
            from pancakebot.llm.intent import interpret
            spec, src = interpret(a.prompt, diameter_mm=a.diameter, d_range=(cfg.min_diameter_mm, cfg.max_diameter_mm))
            print(f"[{src}] {spec.explanation}")
        elif a.text:
            spec = DesignSpec(text_lines=a.text.split("/"), diameter_mm=a.diameter)
        else:
            spec = DesignSpec(icons=[IconSpec(name=a.shape, size="large")], diameter_mm=a.diameter)
        spec = spec.model_copy(update={"pancake_shape": shape if spec.pancake_shape == "circle" else spec.pancake_shape})
        design, warnings = compose(spec, cfg)
        for w in warnings:
            print("warning:", w)
    learner = Learner(path=None) if a.learned == "none" else \
        Learner(path=ROOT / "data" / "learned" / f"params_{a.learned}.json")
    if a.dry:
        cfg.extruder.mm3_per_unit = 1e12          # every E delta rounds to 0 -> pure motion
        cfg.extruder.prime_mm3 = cfg.extruder.retract_mm3 = 0
    job = plan(design, cfg, learner)
    lines = full_program(job, cfg)
    out = Path(a.out or ROOT / "results" / f"{design.title.replace(' ', '_')[:30] or 'pancake'}{'_dry' if a.dry else ''}.gcode")
    out.parent.mkdir(exist_ok=True)
    out.write_text("\n".join(lines) + "\n")
    print(f"wrote {out}: {len(lines)} lines, {job.stats}")


if __name__ == "__main__":
    main()
