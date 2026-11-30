"""Pretend to be the robot's ESP32 (FluidNC) on the network - for testing the
HMI's Wi-Fi path with no hardware.

  python scripts/fake_esp32.py                 # listens on 127.0.0.1:2323
  then in the HMI: Machine -> "Hardware-in-the-loop", address 127.0.0.1:2323, Connect
  (HIL simulates batter + camera; "Robot over Wi-Fi" would also need a real camera)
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
    ap.add_argument("--port", type=int, default=2323)
    ap.add_argument("--speedup", type=float, default=10.0)
    a = ap.parse_args()
    cfg = MachineConfig.load()
    fake = FakeGrbl(cfg, speedup=a.speedup, network=True)
    fake.listener.close()                               # rebind on the requested port
    import socket
    fake.listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    fake.listener.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    fake.listener.bind(("127.0.0.1", a.port))
    fake.listener.listen(1)
    fake.port = f"socket://127.0.0.1:{a.port}"
    fake.start()
    print(f"fake ESP32 (FluidNC protocol, {a.speedup:.0f}x speed) listening on 127.0.0.1:{a.port} - Ctrl+C to stop",
          flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        fake.close()


if __name__ == "__main__":
    main()
