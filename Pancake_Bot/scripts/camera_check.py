"""Check the overhead camera: the USB webcam on the laptop (run this first when it is mounted).

  python scripts/camera_check.py --list          # a photo from every camera, to find the webcam's index
  python scripts/camera_check.py                 # the webcam at camera.index in config/machine.json
  python scripts/camera_check.py --index 1       # another camera
  python scripts/camera_check.py --image f.jpg   # a saved photo
  python scripts/camera_check.py --sim           # synthetic camera (sanity check)

A laptop's own camera is usually index 0, so the webcam over the pan is often 1. On a Mac the
first run asks to let your terminal use the camera (System Settings > Privacy & Security > Camera).

Without a calibration yet it confirms the camera is reachable and saves a frame.
With one (after "Calibrate camera" in the app, or markers in marker mode) it
reports resolution on the pan (need >= 2 px/mm), finds the pan, and writes a
rectified top view with a 20 mm grid to results/ - the grid must look square.
"""
import argparse
import sys
from pathlib import Path

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import DATA_DIR, ROOT, MachineConfig  # noqa: E402
from pancakebot.machine.serial_machine import SerialError  # noqa: E402
from pancakebot.vision.autocal import detect_pan, load_calibration  # noqa: E402
from pancakebot.vision.calibration import CalibrationError, calibrate  # noqa: E402


def grab(cfg, a):
    if a.image:
        return cv2.imread(a.image)
    if a.sim:
        from pancakebot.machine.sim_machine import SimMachine
        return SimMachine(cfg).capture()
    from pancakebot.machine.serial_machine import SerialMachine
    m = SerialMachine(cfg, port="unused")
    if a.index is not None:
        m.camera_index = a.index
    try:
        return m.capture()                              # the USB webcam
    except SerialError as e:
        sys.exit(str(e))
    finally:
        m.close()


def list_cameras(cfg, out: Path, n: int = 6):
    """Save one photo from each camera that answers, so you can see which index is the webcam."""
    found = []
    for i in range(n):
        cap = cv2.VideoCapture(i)
        ok, frame = False, None
        if cap.isOpened():
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, cfg.camera.width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, cfg.camera.height)
            for _ in range(5):                          # the first frames are often dark
                ok, frame = cap.read()
        cap.release()
        if ok and frame is not None:
            path = out / f"camera_check_index{i}.jpg"
            cv2.imwrite(str(path), frame)
            found.append(i)
            print(f"camera {i}: {frame.shape[1]}x{frame.shape[0]} -> results/{path.name}")
    if not found:
        sys.exit("no camera answered. Is the webcam plugged in? On a Mac, allow camera access for your "
                 "terminal app (System Settings > Privacy & Security > Camera)")
    print(f"open the photos, then set camera.index in config/machine.json to the webcam above the pan "
          f"(now {cfg.camera.index})")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--image")
    ap.add_argument("--sim", action="store_true")
    ap.add_argument("--index", type=int)
    ap.add_argument("--list", action="store_true", help="save a photo from every camera on this computer")
    a = ap.parse_args()
    cfg = MachineConfig.load()
    out = ROOT / "results"
    out.mkdir(exist_ok=True)
    if a.list:
        list_cameras(cfg, out)
        return
    img = grab(cfg, a)
    cv2.imwrite(str(out / "camera_check_raw.jpg"), img)
    print(f"camera OK: frame {img.shape[1]}x{img.shape[0]} -> results/camera_check_raw.jpg")
    if cfg.camera.calibration == "markers":
        try:
            cal = calibrate(img, cfg)
        except CalibrationError as e:
            sys.exit(f"marker calibration failed: {e}")
    else:
        kind = "sim" if a.sim else "hardware"
        cal = load_calibration(DATA_DIR / "calibration" / f"camera_{kind}.json", cfg, same_geometry=a.sim)
        if cal is None:
            print("not calibrated yet - aim the camera so the whole pan is in view, then press "
                  "'Calibrate camera' in the app (it pipes 9 batter dots) and run this again.")
            return
    rect = cal.rectify(img)
    for mm in range(0, int(cfg.workspace_mm[0]) + 1, 20):
        u = int((mm - cal.lo[0]) * cal.ppm)
        cv2.line(rect, (u, 0), (u, rect.shape[0]), (0, 255, 0), 1)
    for mm in range(0, int(cfg.workspace_mm[1]) + 1, 20):
        v = int((mm - cal.lo[1]) * cal.ppm)
        cv2.line(rect, (0, v), (rect.shape[1], v), (0, 255, 0), 1)
    cv2.imwrite(str(out / "camera_check_rectified.jpg"), np.flipud(rect))
    c = np.asarray(cfg.pancake_center_mm, float)
    px = cv2.perspectiveTransform(np.array([[c], [c + (1.0, 0.0)]]), np.linalg.inv(cal.H_img2mm)).reshape(2, 2)
    ppmm = float(np.linalg.norm(px[1] - px[0]))
    print(f"calibration residual {cal.reproj_err_mm:.3f} mm; camera resolution at the pan {ppmm:.2f} px/mm "
          f"({'OK' if ppmm >= 2.0 else 'LOW - use a higher camera resolution or move it closer'})")
    print(detect_pan(cal.rectify(img), cal, cfg).message)
    print("wrote results/camera_check_rectified.jpg (20 mm grid)")


if __name__ == "__main__":
    main()
