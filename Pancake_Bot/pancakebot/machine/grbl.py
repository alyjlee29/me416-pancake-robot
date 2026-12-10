"""grbl-Mega-5X settings for the robot's MKS Gen L board, generated from config/machine.json.

The MKS Gen L V1.0 (an ATmega2560, like an Arduino Mega) runs grbl-Mega-5X, built with the edits in
firmware/grbl/README.md. Its stepper sockets: Y socket = X, E0 and Z sockets = the two Y motors
(Z is a clone of Y), E1 = the batter pump (G-code axis Z), X socket empty. With these settings GRBL owns
the machine's own safety, so it holds
even if the laptop crashes, the USB cable comes out or the app sends a bad line:

  * homing ($22): X and both Y motors to the front-left switches. The pump never homes
  * after power-up it won't move until it has homed (GRBL's homing lock)
  * soft limits ($20): it refuses any move outside the travel in machine.json
  * the Stop / Start / E-stop buttons, if wired to the board (firmware/grbl/README.md)
  * top speeds, accelerations and cornering, the same values the simulator plans with

The laptop keeps the planning, the camera and the learning.

GRBL keeps its settings in the board's EEPROM. Write them over USB with
    python scripts/grbl_settings.py --apply --port /dev/cu.usbserial-110
and the app compares them with machine.json every time it connects.
"""
from __future__ import annotations

from dataclasses import dataclass

from ..config import MachineConfig
from ..sim.motion import JUNCTION_DEVIATION_MM

# grbl-Mega-5X's axis letters in axis order, as `$I` prints them ([AXS:5:XYYAZ]): X (on the Y socket) and Y (on E0)
# by the cpu_map.h edit, the second Y motor (Z socket; same letter = a clone), A (X socket: no motor) and the pump (E1, G-code Z).
AXES = "XYYAZ"
X, Y, Y2, PUMP = 0, 1, 2, 4       # axis numbers: settings $100+n, $110+n, $120+n, $130+n and bit 1<<n in masks

# GRBL settings stored as integers (masks, switches, milliseconds); every other one is a float.
INT_SETTINGS = frozenset({0, 1, 2, 3, 4, 5, 6, 10, 13, 20, 21, 22, 23, 26, 32})

# A build of GRBL that the Pancake Bot can home with lists this letter in its `$I` [OPT:...] line:
# HOMING_FORCE_SET_ORIGIN, edit 3 in firmware/grbl/README.md.
ORIGIN_BUILD_OPTION = "Z"
FLASH = "Flash grbl-Mega-5X with the edits in firmware/grbl/README.md"
STOCK_BUILD = ("the MKS board's GRBL wasn't built with HOMING_FORCE_SET_ORIGIN, so homing would put the work area "
               f"outside its limits. {FLASH}, or set gcode.home_cmd to \"\" while no limit switches are fitted")
UNKNOWN_BUILD = ("the MKS board's firmware didn't report its build options ($I), so it isn't grbl-Mega-5X built for "
                 f"this robot. {FLASH}, or set gcode.home_cmd to \"\" while no limit switches are fitted")


def wrong_axes(axes: str) -> str:
    """Why the app won't drive a build whose axes differ from AXES (pump moves would turn a Y motor)."""
    got = f"axes {axes}" if axes else "no axis list ($I has no [AXS:] line, so it isn't grbl-Mega-5X)"
    return (f"the MKS board's GRBL reports {got}, not {AXES}: X on the Y socket, Y on E0, the second Y motor on the Z socket, "
            f"A (X socket, empty) and the pump on E1 as Z. On this build pump moves could drive a Y motor. {FLASH}")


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
    """Every GRBL setting the Pancake Bot depends on (axis 4 has no motor, so its $103/$113/$123/$133 aren't)."""
    g, ext = cfg.gcode, cfg.extruder
    if g.dialect != "grbl":
        raise ValueError("the MKS board runs GRBL: set gcode.dialect to grbl")
    if g.extruder_axis.upper() != "Z":
        raise ValueError("the pump is grbl-Mega-5X's Z axis (E1 socket): set gcode.extruder_axis to Z")
    if cfg.z.enabled:
        raise ValueError("a nozzle lift isn't in this build: Z is the pump (firmware/grbl/README.md)")
    W, H = cfg.workspace_mm
    switches = bool(g.home_cmd)
    xy_rate = cfg.travel_speed_mm_s * 60.0          # G0 runs at max rate: keep it what the planner assumes
    # Pump: fastest rate any move asks of it (suck-back, or the fill flow), with room for the learned
    # flow multiplier. Its acceleration must not slow down coordinated X/Y/pump drawing moves.
    units_per_mm = cfg.mm3_per_mm("fill") / ext.mm3_per_unit
    fill_rate = units_per_mm * cfg.fill_speed_mm_s * 60.0
    retract_rate = ext.retract_speed_mm3_s / ext.mm3_per_unit * 60.0
    pump_rate = 2.0 * max(fill_rate, retract_rate)
    pump_accel = max(1.0, 4.0 * cfg.accel_mm_s2 * units_per_mm)
    # The second Y motor is a clone: it needs Y's numbers exactly, or the gantry racks.
    axis = [(X, "X", g.x_steps_per_mm, xy_rate, cfg.accel_mm_s2, W),
            (Y, "Y", g.y_steps_per_mm, xy_rate, cfg.accel_mm_s2, H),
            (Y2, "second Y motor", g.y_steps_per_mm, xy_rate, cfg.accel_mm_s2, H)]
    return [
        Setting(0, 10, "step pulse", "us"),
        Setting(1, 255, "step idle delay", note="255 = motors stay powered, so the gantry stays square and the pump holds"),
        Setting(2, 0, "step pulse invert"),
        Setting(3, g.dir_invert_mask, "direction invert",
                note="1 = X, 2 = Y, 4 = second Y motor, 16 = pump (gcode.dir_invert_mask)"),
        Setting(4, 0, "step enable invert"),
        Setting(5, int(g.limit_pins_invert), "limit pins invert",
                note="0: firmware edit 4 reads the NC switches (gcode.limit_pins_invert)"),
        Setting(6, 0, "probe pin invert"),
        Setting(10, 1, "status report", note="machine position"),
        Setting(11, JUNCTION_DEVIATION_MM, "junction deviation", "mm", "corners like the simulator"),
        Setting(12, 0.002, "arc tolerance", "mm"),
        Setting(13, 0, "report in inches", note="0 = mm"),
        # $22 before $20: GRBL refuses soft limits (error:10) while homing is off, as on a fresh flash.
        Setting(22, int(switches), "homing", note="X and both Y motors; locked after power-up until homed"
                if switches else "0 while no limit switches are fitted (gcode.home_cmd is empty)"),
        Setting(20, int(switches), "soft limits", note="refuse moves outside the travel (needs homing)"),
        Setting(21, 0, "hard limits", note="the switches only home (motor noise on their wires trips false alarms)"),
        Setting(23, (1 << X) | (1 << Y) | (1 << Y2), "homing direction invert",
                note="X and both Y motors home toward the front-left"),
        Setting(24, 200.0, "homing feed", "mm/min"),
        Setting(25, 2000.0, "homing seek", "mm/min"),
        Setting(26, 250, "homing debounce", "ms"),
        Setting(27, 1.5, "homing pull-off", "mm"),
        *[Setting(100 + n, steps, f"{name} steps/mm", note=f"gcode.{'x' if n == X else 'y'}_steps_per_mm")
          for n, name, steps, *_ in axis],
        Setting(100 + PUMP, g.pump_steps_per_unit, "pump steps/unit",
                note=f"1 unit = {ext.mm3_per_unit:g} mm3 of batter. MEASURE: gcode.pump_steps_per_unit"),
        *[Setting(110 + n, rate, f"{name} max rate", "mm/min", "travel_speed_mm_s") for n, name, _, rate, *_ in axis],
        Setting(110 + PUMP, pump_rate, "pump max rate", "units/min"),
        *[Setting(120 + n, acc, f"{name} acceleration", "mm/s2", "accel_mm_s2") for n, name, _, _, acc, _ in axis],
        Setting(120 + PUMP, pump_accel, "pump acceleration", "units/s2"),
        *[Setting(130 + n, travel, f"{name} travel", "mm", "workspace_mm") for n, name, *_, travel in axis],
        Setting(130 + PUMP, 0.0, "pump travel", note="0 = no soft limit: the pump never homes"),
    ]


def render(cfg: MachineConfig) -> str:
    """firmware/grbl/settings.txt"""
    L = [
        "; grbl-Mega-5X settings for the Pancake Bot's MKS Gen L. GENERATED from config/machine.json by",
        "; scripts/grbl_settings.py: edit machine.json and regenerate rather than editing this file.",
        "; Flash grbl-Mega-5X with the edits in firmware/grbl/README.md first, then write these to the board:",
        ";   python scripts/grbl_settings.py --apply --port <the board's port>",
        "; (or paste the lines into a GRBL sender's console). GRBL keeps them in its EEPROM.",
        "; Axes: Y socket = X, E0 = Y, Z = second Y motor ($1x2), E1 = pump ($1x4, G-code Z), X socket empty ($1x3 unused).",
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
    """What the MKS board's GRBL settings (`$$`) get wrong, compared with machine.json."""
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
    return (f"The MKS board's GRBL settings don't match config/machine.json ({shown}). "
            f"Write them with: python scripts/grbl_settings.py --apply --port {port}")
