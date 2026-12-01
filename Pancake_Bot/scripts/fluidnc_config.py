"""Write the ESP32's FluidNC config (firmware/fluidnc/config.yaml) from config/machine.json.

  python scripts/fluidnc_config.py            # (re)write it
  python scripts/fluidnc_config.py --check    # exit 1 if it is out of date with machine.json

Then fill in the pins for your controller board, upload it to the ESP32 as config.yaml
(FluidNC web UI > Files, or $Xmodem/Receive=config.yaml from FluidTerm) and restart the ESP32.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pancakebot.config import MachineConfig  # noqa: E402
from pancakebot.machine.fluidnc import render_config  # noqa: E402

OUT = ROOT / "firmware" / "fluidnc" / "config.yaml"


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--check", action="store_true", help="only check that the file is up to date")
    a = ap.parse_args()
    text = render_config(MachineConfig.load())
    if a.check:
        if not a.out.exists() or a.out.read_text() != text:
            print(f"{a.out} is out of date: run python scripts/fluidnc_config.py", file=sys.stderr)
            sys.exit(1)
        print(f"{a.out} is up to date")
        return
    a.out.parent.mkdir(parents=True, exist_ok=True)
    a.out.write_text(text)
    print(f"wrote {a.out}")


if __name__ == "__main__":
    main()
