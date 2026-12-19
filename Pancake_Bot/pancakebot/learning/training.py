"""Training curricula per art class + the training loop.

Classes come from the customer survey (18 responses, Nov 2026):
  logo / custom image  16/18  <- most wanted
  letters / numbers     8/18
  pancake size control  8/18  (a parameter of every class)
  simple shapes         7/18
Each class trains on *varied* designs so the learned model generalises to
new requests of that class instead of memorising one picture.
"""
from __future__ import annotations

from shutil import copyfile

import numpy as np

from ..config import DATA_DIR, MachineConfig
from ..design.compose import UPLOAD_DIR, compose
from ..design.spec import DesignSpec, IconSpec

SAMPLE_DIR = DATA_DIR / "sample_logos"

TEXT_SET = [["HAPPY", "BIRTHDAY", "BOB"], ["GOOD", "MORNING"], ["I ♥ MOM"], ["CONGRATS", "2026"],
            ["HELLO", "WORLD"], ["GO", "TEAM!"], ["LOVE", "YOU"], ["THANK", "YOU"], ["HAPPY", "FRIDAY"],
            ["WELCOME", "HOME"], ["MERRY", "XMAS"], ["SUNDAY", "BRUNCH"], ["NO. 1", "DAD"], ["YUM!"],
            ["ABCDEFG", "HIJKLMN"], ["OPQRSTU", "VWXYZ"], ["0123456", "789?!&"]]
SHAPE_SET = ["heart", "star", "smiley", "cat", "flower", "sun", "cake", "house", "tree", "fish", "paw",
             "balloon", "crown", "moon", "snowman", "snowflake", "circle"]


# The experiments reserve the last two logos for evaluation.
LOGO_NAMES = ("bolt", "cup", "leaf", "monogram", "rocket")


def ensure_sample_logos() -> list[str]:
    """Make the bundled training images available to the design loader."""
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ids = []
    for name in LOGO_NAMES:
        image_id = f"sample_{name}"
        target = UPLOAD_DIR / f"{image_id}.png"
        if not target.exists():
            copyfile(SAMPLE_DIR / f"{name}.png", target)
        ids.append(image_id)
    return ids


def training_specs(cls: str, n: int, rng: np.random.Generator, diameter=150.0) -> list[DesignSpec]:
    logos = ensure_sample_logos() if cls == "logo" and n > 0 else []
    out = []
    for k in range(n):
        if cls == "text":
            lines = TEXT_SET[k % len(TEXT_SET)]
            out.append(DesignSpec(category="text", text_lines=lines, diameter_mm=diameter))
        elif cls == "shape":
            name = SHAPE_SET[k % len(SHAPE_SET)]
            out.append(DesignSpec(category="shape", icons=[IconSpec(name=name, size="large")], diameter_mm=diameter))
        elif cls == "logo":
            out.append(DesignSpec(category="logo", image_id=logos[k % len(logos)], diameter_mm=diameter))
        else:
            raise ValueError(f"no curriculum for class {cls}")
    return out


def train(runner, cfg: MachineConfig, cls: str, n: int, on_event=None, seed: int = 0, mode: str = "class",
          on_result=None):
    rng = np.random.default_rng(seed)
    results = []
    for k, spec in enumerate(training_specs(cls, n, rng)):
        if getattr(runner, "abort", False) and k > 0:
            break
        design, _ = compose(spec, cfg)
        res = runner.run(design, mode)
        if on_result:
            on_result(res)
        s = res.meas.summary()
        results.append(s)
        if on_event:
            on_event({"stage": "train", "cls": cls, "trial": k + 1, "of": n, "title": design.title, "summary": s})
    return results
