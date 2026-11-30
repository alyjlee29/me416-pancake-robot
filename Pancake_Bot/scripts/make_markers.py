"""Print-ready ArUco fiducial sheet (300 DPI, exact size) for the camera.

  python scripts/make_markers.py          -> results/aruco_markers.png

Print at 100% scale (no "fit to page"), check the 30 mm scale bar with a ruler,
glue each marker flat on the machine frame just outside the griddle at the
positions in config/machine.json (camera.marker_centers_mm), with the label
text pointing toward +Y (away from the operator). Markers must not get hot or
covered in batter; laminate them or print on cardstock.
"""
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import ROOT, MachineConfig  # noqa: E402

DPI = 300
MM = DPI / 25.4


def main():
    cfg = MachineConfig.load()
    cam = cfg.camera
    d = cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, cam.aruco_dict))
    side = int(round(cam.marker_size_mm * MM))
    W, H = int(210 * MM), int(297 * MM)                      # A4 / close to Letter
    page = np.full((H, W), 255, np.uint8)
    cells = [(0.27, 0.22), (0.73, 0.22), (0.27, 0.58), (0.73, 0.58)]
    for (fx, fy), (mid, pos) in zip(cells, sorted(cam.marker_centers_mm.items())):
        x, y = int(fx * W - side / 2), int(fy * H - side / 2)
        page[y:y + side, x:x + side] = cv2.aruco.generateImageMarker(d, int(mid), side)
        q = int(6 * MM)                                       # cut line with a quiet zone
        cv2.rectangle(page, (x - q, y - q), (x + side + q, y + side + q), 160, 2)
        cv2.putText(page, f"id {mid}  at ({pos[0]:.0f}, {pos[1]:.0f}) mm   +Y ^", (x - q, y - q - 18),
                    cv2.FONT_HERSHEY_SIMPLEX, 1.1, 0, 2)
    y0 = int(0.82 * H)
    x0 = int(0.15 * W)
    cv2.rectangle(page, (x0, y0), (x0 + side, y0 + 25), 0, -1)
    cv2.putText(page, f"scale check: this bar must measure {cam.marker_size_mm:.0f} mm", (x0, y0 + 75),
                cv2.FONT_HERSHEY_SIMPLEX, 1.2, 0, 2)
    out = ROOT / "results" / "aruco_markers.png"
    out.parent.mkdir(exist_ok=True)
    cv2.imwrite(str(out), page, [cv2.IMWRITE_PNG_COMPRESSION, 9])
    print(f"wrote {out} ({cam.aruco_dict}, {cam.marker_size_mm} mm markers) - print at 100% scale, {DPI} DPI")


if __name__ == "__main__":
    main()
