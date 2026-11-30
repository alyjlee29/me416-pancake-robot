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


def ensure_sample_logos() -> list[str]:
    """Generate a few generic 'logo' images (no real brands) for training the
    logo class. Returns their upload ids."""
    import cv2
    SAMPLE_DIR.mkdir(parents=True, exist_ok=True)
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    ids = []

    def save(name, img):
        p = UPLOAD_DIR / f"sample_{name}.png"
        if not p.exists():
            cv2.imwrite(str(p), img)
            cv2.imwrite(str(SAMPLE_DIR / f"{name}.png"), img)
        ids.append(f"sample_{name}")

    W = 400
    blank = lambda: np.full((W, W, 3), 255, np.uint8)
    img = blank()                                                     # lightning bolt
    cv2.fillPoly(img, [np.array([[230, 20], [110, 220], [190, 220], [150, 380], [300, 160], [215, 160], [270, 20]])], (0, 0, 0))
    save("bolt", img)
    img = blank()                                                     # coffee cup with steam
    cv2.rectangle(img, (90, 170), (270, 350), (0, 0, 0), -1)
    cv2.ellipse(img, (275, 250), (55, 50), 0, -90, 90, (0, 0, 0), 22)
    for x in (130, 180, 230):
        pts = np.array([[x + 12 * np.sin(t), 150 - 20 * t] for t in np.linspace(0, 5, 20)], np.int32)
        cv2.polylines(img, [pts], False, (0, 0, 0), 12)
    save("cup", img)
    img = blank()                                                     # leaf
    cv2.ellipse(img, (200, 200), (150, 80), -35, 0, 360, (0, 0, 0), -1)
    cv2.line(img, (85, 300), (300, 110), (255, 255, 255), 10)
    save("leaf", img)
    img = blank()                                                     # monogram badge
    cv2.circle(img, (200, 200), 180, (0, 0, 0), 26)
    cv2.putText(img, "PB", (85, 255), cv2.FONT_HERSHEY_DUPLEX, 4.5, (0, 0, 0), 22)
    save("monogram", img)
    img = blank()                                                     # rocket
    body = np.array([[200, 30], [260, 120], [260, 290], [140, 290], [140, 120]])
    cv2.fillPoly(img, [body], (0, 0, 0))
    cv2.fillPoly(img, [np.array([[140, 220], [80, 320], [140, 290]]), np.array([[260, 220], [320, 320], [260, 290]])], (0, 0, 0))
    cv2.circle(img, (200, 160), 28, (255, 255, 255), -1)
    save("rocket", img)
    return ids


def training_specs(cls: str, n: int, rng: np.random.Generator, diameter=150.0) -> list[DesignSpec]:
    out = []
    for k in range(n):
        if cls == "text":
            lines = TEXT_SET[k % len(TEXT_SET)]
            out.append(DesignSpec(category="text", text_lines=lines, diameter_mm=diameter))
        elif cls == "shape":
            name = SHAPE_SET[k % len(SHAPE_SET)]
            out.append(DesignSpec(category="shape", icons=[IconSpec(name=name, size="large")], diameter_mm=diameter))
        elif cls == "logo":
            ids = ensure_sample_logos()
            out.append(DesignSpec(category="logo", image_id=ids[k % len(ids)], diameter_mm=diameter))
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
