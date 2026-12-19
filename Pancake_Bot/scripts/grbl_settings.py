"""The Arduino's GRBL settings (firmware/grbl/settings.txt), made from config/machine.json.

  python scripts/grbl_settings.py                                   # (re)write settings.txt
  python scripts/grbl_settings.py --check                           # exit 1 if it is out of date
  python scripts/grbl_settings.py --apply --port /dev/cu.usbmodem1101   # write them to the Arduino
  python scripts/grbl_settings.py --show --port COM3                # only compare the Arduino with machine.json

Flash grbl-Mega-5X with the edits in firmware/grbl/README.md first. GRBL keeps its settings in
the Arduino's EEPROM, so --apply is needed once, and again whenever machine.json changes
(the app warns when they differ). Close the app (or pick Simulation in it) first: only one
program can use the Arduino's port at a time.
"""
import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from pancakebot.config import MachineConfig  # noqa: E402
from pancakebot.machine import grbl  # noqa: E402

OUT = ROOT / "firmware" / "grbl" / "settings.txt"


def apply(machine, cfg: MachineConfig) -> list[str]:
    """Write every setting to a connected SerialMachine, read them back, return what still differs."""
    for s in grbl.settings(cfg):
        machine.send(f"${s.num}={s.text}", timeout=5)        # GRBL acks once it is in EEPROM
    return read_back(machine, cfg)


def read_back(machine, cfg: MachineConfig) -> list[str]:
    machine.grbl_settings = {}
    machine.send("$$", timeout=5)
    return grbl.differences(cfg, machine.grbl_settings)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", type=Path, default=OUT)
    ap.add_argument("--check", action="store_true", help="only check that settings.txt is up to date")
    ap.add_argument("--apply", action="store_true", help="write the settings to the Arduino on --port")
    ap.add_argument("--show", action="store_true", help="compare the Arduino on --port with machine.json")
    ap.add_argument("--port", help="the Arduino's port (default: gcode.port, or the one Arduino plugged in)")
    a = ap.parse_args()
    cfg = MachineConfig.load()
    text = grbl.render(cfg)
    if a.check:
        if not a.out.exists() or a.out.read_text() != text:
            sys.exit(f"{a.out} is out of date: run python scripts/grbl_settings.py")
        print(f"{a.out} is up to date")
        return
    if not (a.apply or a.show):
        a.out.parent.mkdir(parents=True, exist_ok=True)
        a.out.write_text(text)
        print(f"wrote {a.out}")
        return

    from pancakebot.machine.serial_machine import (
        SerialError,
        SerialMachine,
        find_arduino,
    )
    port = a.port or cfg.gcode.port or find_arduino()
    if not port:
        sys.exit("give --port (the Arduino's port: /dev/cu.usbmodem... on a Mac, COM3 on Windows)")
    m = SerialMachine(cfg, port=port, ack_timeout=10)
    try:
        m.connect()
        print(f"connected to {m.firmware or 'GRBL'} on {port}")
        diffs = apply(m, cfg) if a.apply else read_back(m, cfg)
    except SerialError as e:
        sys.exit(str(e))
    finally:
        m.close()
    if diffs:
        print("still different from machine.json:\n  " + "\n  ".join(diffs))
        sys.exit(1)
    print(("wrote and checked" if a.apply else "matches machine.json:") + f" {len(grbl.settings(cfg))} settings")


if __name__ == "__main__":
    main()
