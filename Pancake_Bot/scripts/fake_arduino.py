"""Pretend to be the robot's MKS board (grbl-Mega-5X), to try the app's robot path with no hardware.

  python scripts/fake_arduino.py              # Mac/Linux: prints a port like /dev/ttys012
  python scripts/fake_arduino.py --tcp 2323   # Windows (no pseudo-terminals): socket://127.0.0.1:2323
  then in the app: Machine -> "Hardware-in-the-loop", paste that port, Connect
  ("Robot" would also need the real webcam; HIL simulates the batter and the camera)
"""
import argparse
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import MachineConfig  # noqa: E402
from pancakebot.machine.fake_grbl import FakeGrbl  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tcp", type=int, metavar="PORT", help="listen on 127.0.0.1:PORT instead of a pseudo-terminal")
    ap.add_argument("--speedup", type=float, default=10.0)
    a = ap.parse_args()
    cfg = MachineConfig.load()
    tcp = a.tcp is not None
    if not tcp and sys.platform == "win32":
        sys.exit("Windows has no pseudo-terminals: run it with --tcp 2323")
    fake = FakeGrbl(cfg, speedup=a.speedup, network=tcp, tcp_port=a.tcp or 0).start()
    print(f"fake MKS board (grbl-Mega-5X, {a.speedup:g}x speed) on {fake.port} - Ctrl+C to stop", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        fake.close()


if __name__ == "__main__":
    main()
