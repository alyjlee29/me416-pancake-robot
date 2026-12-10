"""GRBL settings for the robot's Arduino Mega, generated from config/machine.json.

The Arduino Mega (with a CNC Shield V3) runs grbl-Mega-5X, built with the edits in
firmware/grbl/README.md: the shield's pin map, three axes, X/Y-only homing, so the pump on Z never
homes, the origin at the home switches, and normally-closed X and Y switches. Shield slots: X = X, Y = Y, A = the second Y motor
(jumpered as a clone of Y, so GRBL sees one Y axis), Z = the batter pump. With these settings GRBL
owns the machine's own safety, so it holds even if the laptop crashes, the USB cable comes out or the
app sends a bad line:

  * homing ($22): X and Y to the front-left switches. The pump on Z never homes
  * after power-up it won't move until it has homed (GRBL's homing lock)
  * soft limits ($20): it refuses any move outside the travel in machine.json
  * the Stop / Start / E-stop buttons, if wired to the Mega (firmware/grbl/README.md, section 2)
  * top speeds, accelerations and cornering, the same values the simulator plans with

The laptop keeps the planning, the camera and the learning.

GRBL keeps its settings in the Arduino's EEPROM. Write them over USB with
    python scripts/grbl_settings.py --apply --port /dev/cu.usbmodem1101
and the app compares them with machine.json every time it connects.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..config import MachineConfig
from ..sim.motion import JUNCTION_DEVIATION_MM

X, Y, PUMP = 0, 1, 2               # axis numbers: settings $100+n, $110+n, $120+n, $130+n and bit 1<<n in masks

# The pump turns one way for ever, but soft limits cover every axis. With the pump's bit set in
# $23 (and the origin build option) GRBL allows it 0..$132 from where it was at power-up, so it
# can never be stopped by a limit: 100 000 units is 100 L of batter.
PUMP_SOFT_TRAVEL = 100000.0

# GRBL settings stored as integers (masks, switches, milliseconds); every other one is a float.
INT_SETTINGS = frozenset({0, 1, 2, 3, 4, 5, 6, 10, 13, 20, 21, 22, 23, 26, 32})

# A build of GRBL that the Pancake Bot can home with lists this letter in its `$I` [OPT:...] line:
# HOMING_FORCE_SET_ORIGIN, one of the edits in firmware/grbl/README.md.
ORIGIN_BUILD_OPTION = "Z"
STOCK_BUILD = ("the Arduino runs a stock build of GRBL. Its homing would run the batter pump (the pump is on Z) "
               "and put the work area outside its limits. Flash grbl-Mega-5X again with the edits in "
               "firmware/grbl/README.md, or set gcode.home_cmd to \"\" while no limit switches are fitted")
UNKNOWN_BUILD = ("the Arduino's firmware didn't report its build options ($I), so it isn't GRBL built for this "
                 "robot, and its homing could run the batter pump. Flash grbl-Mega-5X with the edits in "
                 "firmware/grbl/README.md, or set gcode.home_cmd to \"\" while no limit switches are fitted")

# grbl-Mega-5X's `$I` [AXS:3:XYZ] line: the axes in status-report order. Any other build (e.g. the old MKS
# board's five-axis XYYAZ) would send pump moves to the wrong motor, so the app refuses it.
AXES = "XYZ"
WRONG_AXES = ("the Arduino's GRBL has axes {axes}, not X, Y, Z: it was built for another board (the old MKS build?). "
              "Flash grbl-Mega-5X with the edits in firmware/grbl/README.md")


@dataclass(frozen=True)
class Setting:
    num: int
    value: float
    name: str
    unit: str = ""
    note: str = ""

    @property
    def text(self) -> str:
        return fmt(self.num, self.value)


def fmt(num: int, value: float) -> str:
    """A setting's value the way GRBL prints it in `$$`."""
    return str(int(round(value))) if num in INT_SETTINGS else f"{value:.3f}"


def settings(cfg: MachineConfig) -> list[Setting]:
    """Every GRBL setting the Pancake Bot depends on."""
    g, ext = cfg.gcode, cfg.extruder
    if g.dialect != "grbl":
        raise ValueError("the Arduino runs GRBL: set gcode.dialect to grbl")
    if g.extruder_axis.upper() != "Z":
        raise ValueError("the Pancake Bot's GRBL has only X, Y and Z: put the pump on Z (gcode.extruder_axis)")
    if cfg.z.enabled:
        raise ValueError("a nozzle lift needs Z, which the Pancake Bot's GRBL already uses for the pump")
    W, H = cfg.workspace_mm
    switches = bool(g.home_cmd)
    xy_rate = cfg.travel_speed_mm_s * 60.0          # G0 runs at max rate: keep it what the planner assumes
    # Pump: fastest rate any move asks of it (suck-back, or the fill flow), with room for the learned
    # flow multiplier, or the tested top speed for jogs and priming (the app's pump moves all set their own F).
    # Its acceleration must not slow down coordinated X/Y/pump drawing moves.
    units_per_mm = cfg.mm3_per_mm("fill") / ext.mm3_per_unit
    fill_rate = units_per_mm * cfg.fill_speed_mm_s * 60.0
    retract_rate = ext.retract_speed_mm3_s / ext.mm3_per_unit * 60.0
    pump_rate = max(2.0 * max(fill_rate, retract_rate), g.pump_max_steps_s * 60.0 / g.pump_steps_per_unit)
    pump_accel = max(1.0, 4.0 * cfg.accel_mm_s2 * units_per_mm)
    axis = [(X, "X", g.x_steps_per_mm, "gcode.x_steps_per_mm", W),
            (Y, "Y", g.y_steps_per_mm, "gcode.y_steps_per_mm", H)]   # Y: both motors (the A slot clones Y)
    return [
        Setting(0, 10, "step pulse", "us"),
        Setting(1, 255, "step idle delay", note="255 = motors stay powered, so the gantry stays square and the pump holds"),
        Setting(2, 0, "step pulse invert"),
        Setting(3, g.dir_invert_mask, "direction invert", note="1 = X, 2 = Y, 4 = pump (gcode.dir_invert_mask)"),
        Setting(4, 0, "step enable invert"),
        Setting(5, int(g.limit_pins_invert), "limit pins invert",
                note="0: firmware edit 5 reads the NC X and Y switches (gcode.limit_pins_invert)"),
        Setting(6, 0, "probe pin invert"),
        Setting(10, 1, "status report", note="machine position"),
        Setting(11, JUNCTION_DEVIATION_MM, "junction deviation", "mm", "corners like the simulator"),
        Setting(12, 0.002, "arc tolerance", "mm"),
        Setting(13, 0, "report in inches", note="0 = mm"),
        # $22 before $20: GRBL refuses soft limits (error:10) while homing is off, as on a fresh flash.
        Setting(22, int(switches), "homing", note="X and Y; locked after power-up until homed"
                if switches else "0 while no limit switches are fitted (gcode.home_cmd is empty)"),
        Setting(20, int(switches), "soft limits", note="refuse moves outside the travel (needs homing)"),
        Setting(21, 0, "hard limits", note="the switches only home (motor noise on their wires trips false alarms)"),
        Setting(23, (1 << X) | (1 << Y) | (1 << PUMP), "homing direction invert",
                note="X, Y home toward the front-left; the pump's bit keeps its soft limit positive"),
        Setting(24, 200.0, "homing feed", "mm/min"),
        Setting(25, 2000.0, "homing seek", "mm/min"),
        Setting(26, 250, "homing debounce", "ms"),
        Setting(27, 1.5, "homing pull-off", "mm"),
        *[Setting(100 + n, steps, f"{name} steps/mm", note=key) for n, name, steps, key, _ in axis],
        Setting(100 + PUMP, g.pump_steps_per_unit, "pump steps/unit",
                note=f"1 unit = {ext.mm3_per_unit:g} mm3 of batter. MEASURE: gcode.pump_steps_per_unit"),
        Setting(110, xy_rate, "X max rate", "mm/min", "travel_speed_mm_s"),
        Setting(111, xy_rate, "Y max rate", "mm/min"),
        Setting(112, pump_rate, "pump max rate", "units/min", "gcode.pump_max_steps_s"),
        Setting(120, cfg.accel_mm_s2, "X acceleration", "mm/s2", "accel_mm_s2"),
        Setting(121, cfg.accel_mm_s2, "Y acceleration", "mm/s2"),
        Setting(122, pump_accel, "pump acceleration", "units/s2"),
        Setting(130, W, "X travel", "mm", "workspace_mm"),
        Setting(131, H, "Y travel", "mm", "workspace_mm"),
        Setting(132, PUMP_SOFT_TRAVEL, "pump travel", "units", "never reached"),
    ]


def render(cfg: MachineConfig) -> str:
    """firmware/grbl/settings.txt"""
    L = [
        "; GRBL settings for the Pancake Bot's Arduino Mega. GENERATED from config/machine.json by",
        "; scripts/grbl_settings.py: edit machine.json and regenerate rather than editing this file.",
        "; Flash GRBL with the edits in firmware/grbl/README.md first, then write these to the Arduino:",
        ";   python scripts/grbl_settings.py --apply --port <the Arduino's port>",
        "; (or paste the lines into a GRBL sender's console). GRBL keeps them in its EEPROM.",
        "; CNC Shield V3 slots: X = X, Y = Y, A = second Y motor (jumpered clone of Y), Z = pump.",
    ]
    for s in settings(cfg):
        L.append(f"{'$%d=%s' % (s.num, s.text):<16}; {s.name}" + (f", {s.unit}" if s.unit else "")
                 + (f": {s.note}" if s.note else ""))
    return "\n".join(L) + "\n"


def parse_setting(line: str) -> tuple[int, float] | None:
    """'$100=80.000' -> (100, 80.0); anything else -> None."""
    line = line.split(";")[0].strip()
    if not line.startswith("$") or "=" not in line:
        return None
    num, _, value = line[1:].partition("=")
    try:
        return int(num), float(value)
    except ValueError:
        return None


def differences(cfg: MachineConfig, actual: dict[int, float]) -> list[str]:
    """What the Arduino's GRBL settings (`$$`) get wrong, compared with machine.json."""
    try:
        wanted = settings(cfg)
    except ValueError as e:
        return [str(e)]
    out = []
    for s in wanted:
        if s.num not in actual:
            out.append(f"${s.num} ({s.name}) is missing")
        elif fmt(s.num, actual[s.num]) != s.text:
            out.append(f"${s.num} ({s.name}) is {fmt(s.num, actual[s.num])}, not {s.text}")
    return out


def mismatch_message(diffs: list[str], port: str = "<port>") -> str:
    if not diffs:
        return ""
    shown = "; ".join(diffs[:4]) + (f"; and {len(diffs) - 4} more" if len(diffs) > 4 else "")
    return (f"The Arduino's GRBL settings don't match config/machine.json ({shown}). "
            f"Write them with: python scripts/grbl_settings.py --apply --port {port}")
