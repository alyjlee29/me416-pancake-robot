"""Learning experiment for the report: does the machine get better at each art
class, and does it generalise to designs it never trained on? Runs on the
simulated batter carriage (peristaltic pump on the carriage, nozzle fixed
~60 mm above the pan; see sim/plant.py).

  python scripts/experiment.py            # ~5 min, writes results/
  python scripts/experiment.py --quick    # ~1 min smoke run

Protocol per (dispenser, art class):
  1. baseline: untrained machine draws 3 HELD-OUT designs (learning off)
  2. train: N pancakes of *other* designs in the class (class-level ILC)
  3. test: trained machine draws the same held-out designs (learning off)
Plus: repeat-mode ILC on one exact logo (the "cafe logo every morning" case).
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import MachineConfig, ROOT  # noqa: E402
from pancakebot.design.compose import compose  # noqa: E402
from pancakebot.design.spec import DesignSpec, IconSpec  # noqa: E402
from pancakebot.learning.learner import Learner  # noqa: E402
from pancakebot.learning.training import ensure_sample_logos, training_specs  # noqa: E402
from pancakebot.machine.sim_machine import SimMachine  # noqa: E402
from pancakebot.runner import Runner  # noqa: E402
from pancakebot.sim.plant import PlantTruth  # noqa: E402

OUT = ROOT / "results"
HELD_OUT = {
    "text": [DesignSpec(text_lines=["SEE YOU", "SOON"]), DesignSpec(text_lines=["BEST", "MOM", "EVER!"]),
             DesignSpec(text_lines=["PI = 3.14"])],
    "shape": [DesignSpec(icons=[IconSpec(name="star", size="large")], pancake_shape="circle"),
              DesignSpec(icons=[IconSpec(name="cat", size="large")]),
              DesignSpec(icons=[IconSpec(name="heart", position="border")], text_lines=["XO"])],
    "logo": None,   # filled in after sample logos exist (last 2 logos held out)
}
PLANTS = {"Batter carriage (pump on the carriage)": "rev_g5"}


def run_many(runner, cfg, specs, mode):
    out = []
    for s in specs:
        d, _ = compose(s, cfg)
        out.append(runner.run(d, mode).meas.summary())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--trials", type=int, default=8)
    a = ap.parse_args()
    n = 3 if a.quick else a.trials
    cfg = MachineConfig()
    OUT.mkdir(exist_ok=True)
    logos = ensure_sample_logos()
    HELD_OUT["logo"] = [DesignSpec(image_id=i) for i in logos[-2:]]
    rng = np.random.default_rng(0)
    results = {}
    t0 = time.time()
    for pname, preset in PLANTS.items():
        results[pname] = {}
        for cls in ("text", "shape", "logo"):
            m = SimMachine(cfg, PlantTruth.preset(preset, seed=1))
            L = Learner(path=None)
            r = Runner(m, cfg, L)
            held = HELD_OUT[cls][: (1 if a.quick else None)]
            base = run_many(r, cfg, held, "off")
            train = [s for s in training_specs(cls, n + 2, rng)
                     if not (cls == "logo" and s.image_id in logos[-2:])][:n]
            curve = run_many(r, cfg, train, "class")
            after = run_many(r, cfg, held, "off")
            results[pname][cls] = {
                "train_scores": [c["score"] for c in curve],
                "heldout_before": float(np.mean([b["score"] for b in base])),
                "heldout_after": float(np.mean([b["score"] for b in after])),
                "width_err_before": float(np.mean([b["width_rel_rmse"] or 0 for b in base])),
                "width_err_after": float(np.mean([b["width_rel_rmse"] or 0 for b in after])),
                "f1_before": float(np.mean([b["detail_f1"] or 0 for b in base])),
                "f1_after": float(np.mean([b["detail_f1"] or 0 for b in after])),
                "theta": L.theta(cls).round(3).tolist(), "offset_mm": L.offset().round(2).tolist()}
            print(f"[{time.time() - t0:5.0f}s] {pname:32s} {cls:6s} held-out score "
                  f"{results[pname][cls]['heldout_before']:.1f} -> {results[pname][cls]['heldout_after']:.1f}", flush=True)
        # repeat mode on one exact logo, starting from the class-trained model
        m = SimMachine(cfg, PlantTruth.preset(preset, seed=2))
        L = Learner(path=None)
        r = Runner(m, cfg, L)
        d, _ = compose(DesignSpec(image_id=logos[1]), cfg)
        rep = [r.run(d, "repeat").meas.summary()["score"] for _ in range(n)]
        results[pname]["repeat_logo"] = rep
        print(f"[{time.time() - t0:5.0f}s] {pname:32s} repeat-mode logo {rep[0]:.1f} -> {rep[-1]:.1f}", flush=True)

    (OUT / "summary.json").write_text(json.dumps(results, indent=2))
    plot(results, n)
    table(results)
    print(f"wrote {OUT}/summary.json, learning_curves.png, summary.md")


def plot(results, n):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(1, 4, figsize=(16, 3.8), sharey=True)
    colors = {"Batter carriage (pump on the carriage)": "#4a6fa5"}
    for ax, cls in zip(axes, ("text", "shape", "logo", "repeat_logo")):
        for pname, res in results.items():
            ys = res[cls] if cls == "repeat_logo" else res[cls]["train_scores"]
            ax.plot(range(1, len(ys) + 1), ys, "o-", color=colors[pname], label=pname, lw=2, ms=4)
            if cls != "repeat_logo":
                ax.axhline(res[cls]["heldout_after"], color=colors[pname], ls=":", lw=1)
        ax.set_title({"text": "Letters & numbers", "shape": "Simple shapes", "logo": "Logos / images",
                      "repeat_logo": "Repeat one logo (pointwise ILC)"}[cls], fontsize=11)
        ax.set_xlabel("pancake # (trial)")
        ax.grid(alpha=.3)
        ax.spines[["top", "right"]].set_visible(False)
    axes[0].set_ylabel("quality score (0-100)")
    axes[0].legend(fontsize=8, loc="lower right", frameon=False)
    fig.suptitle("Iterative learning in simulation: each class trains on varied designs "
                 "(dotted = score on held-out designs after training)", fontsize=11)
    fig.tight_layout()
    fig.savefig(OUT / "learning_curves.png", dpi=150)


def table(results):
    lines = ["| Dispenser | Class | Held-out score before -> after | Line-width error before -> after | Shape F1 before -> after |",
             "|---|---|---|---|---|"]
    for pname, res in results.items():
        for cls in ("text", "shape", "logo"):
            r = res[cls]
            lines.append(f"| {pname} | {cls} | {r['heldout_before']:.1f} -> **{r['heldout_after']:.1f}** | "
                         f"{r['width_err_before'] * 100:.0f}% -> {r['width_err_after'] * 100:.0f}% | "
                         f"{r['f1_before']:.2f} -> {r['f1_after']:.2f} |")
        rep = res["repeat_logo"]
        lines.append(f"| {pname} | repeat logo | {rep[0]:.1f} -> **{rep[-1]:.1f}** (same design {len(rep)}x) | | |")
    (OUT / "summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
