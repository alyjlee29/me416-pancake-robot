"""FluidNC config.yaml for the robot's ESP32, generated from config/machine.json.

The ESP32 runs FluidNC. With this config it owns the machine's own safety and limits,
so they hold even if the Pi crashes or sends a bad line:

  * homing: X and Y to the front-left stops, with the two Y motors squared on their own
    switches (Rev G5 has no Z lift: the nozzle is fixed above the pan wall and the pump runs
    on Z; with a Z lift, Z homes up first so the nozzle leaves the pan, and the pump is on A)
  * soft limits: it refuses any move outside the travel in machine.json, whatever the Pi sends
  * start.must_home: after power-up it won't move until it has homed
  * Stop / Start / emergency-stop buttons on the robot (feed hold, cycle start, estop)
  * the nozzle valve on digital output 0 (M62 P0 / M63 P0), switched in step with the motion
  * top speeds and acceleration, the same values the simulator plans with

The Pi keeps the planning, the camera and the learning.

Pin numbers depend on the controller board, which the driver team hasn't chosen yet, so every
pin is NO_PIN and every value nobody has measured yet is marked MEASURE. Regenerate after
editing machine.json:  python scripts/fluidnc_config.py
Syntax follows the FluidNC wiki (config/axes, homing_and_limit_switches, control, user_outputs,
start_group pages).
"""
from __future__ import annotations

from ..config import MachineConfig

# X/Y: 1.8 degree steppers (200 full steps per turn), 16 microsteps, GT2 belt on 20-tooth
# pulleys = 40 mm per motor turn (docs/PROJECT_PLAN.md, bring-up step 1).
FULL_STEPS = 200
MICROSTEPS = 16
BELT_MM_PER_TURN = 40.0
XY_STEPS_PER_MM = FULL_STEPS * MICROSTEPS / BELT_MM_PER_TURN

# Not measured yet. Placeholders so the file is complete; each one is flagged in the YAML.
Z_STEPS_PER_MM = 100.0          # only with a Z lift: depends on its drive
PUMP_STEPS_PER_UNIT = 1000.0    # pump: steps per G-code unit (= extruder.mm3_per_unit of batter)
Z_HOME_MM = 60.0                # only with a Z lift: nozzle height above the pan floor at the Z switch


def _f(v: float) -> str:
    return f"{v:.3f}"


def _stepper(indent: str) -> list[str]:
    return [f"{indent}stepstick:",
            f"{indent}  step_pin: NO_PIN        # PINS: driver team",
            f"{indent}  direction_pin: NO_PIN",
            f"{indent}  disable_pin: NO_PIN"]


def _motor(name: str, limit_pin: str | None, note: str = "") -> list[str]:
    out = [f"    {name}:{note}"]
    if limit_pin is not None:
        out += [f"      {limit_pin}: NO_PIN      # PINS: limit switch, e.g. gpio.NN:low:pu",
                "      hard_limits: false",
                "      pulloff_mm: 1.500"]
    return out + _stepper("      ")


def _z_axis(cfg: MachineConfig, z_home_mm: float) -> list[str]:
    """Only for a machine with a Z lift (z.enabled): Z homes up first, out of the pan."""
    return [
        "  # Z: nozzle lift. Z0 = nozzle touching the pan floor. Homes UP first, so the nozzle is out",
        "  # of the pan before X/Y move; soft limits then keep it above the pan floor.",
        "  z:",
        f"    steps_per_mm: {_f(Z_STEPS_PER_MM)}     # MEASURE: depends on the Z drive",
        f"    max_rate_mm_per_min: {_f(cfg.z.speed_mm_s * 60.0)}",
        "    acceleration_mm_per_sec2: 200.000",
        f"    max_travel_mm: {_f(z_home_mm)}",
        "    soft_limits: true",
        "    homing:",
        "      cycle: 1",
        "      positive_direction: true",
        f"      mpos_mm: {_f(z_home_mm)}          # MEASURE: nozzle height above the pan floor at the Z switch",
        "      seek_mm_per_min: 600.000",
        "      feed_mm_per_min: 100.000",
        "      settle_ms: 250",
        *_motor("motor0", "limit_pos_pin"),
        "",
    ]


def render_config(cfg: MachineConfig, z_home_mm: float = Z_HOME_MM) -> str:
    g, ext, z = cfg.gcode, cfg.extruder, cfg.z
    pump = g.extruder_axis.upper()
    if g.dialect != "grbl" or pump not in ("Z", "A"):
        raise ValueError("the FluidNC config expects gcode.dialect = grbl with the pump on the Z or A axis")
    if z.enabled and pump == "Z":
        raise ValueError("Z is the nozzle lift: put the pump on A (gcode.extruder_axis)")
    if z.enabled and z_home_mm <= z.clear_mm:
        raise ValueError(f"Z must home above z.clear_mm ({z.clear_mm} mm), or park moves would hit the limit")
    xy_cycle = 2 if z.enabled else 1                # with a Z lift, Z homes first (cycle 1)
    W, H = cfg.workspace_mm
    xy_rate = cfg.travel_speed_mm_s * 60.0          # G0 runs at max_rate: keep it what the planner assumes
    # Pump: fastest rate any move asks of it (suck-back, or the fill flow), with room for the learned
    # flow multiplier. Its acceleration must not slow down coordinated X/Y/pump drawing moves.
    units_per_mm = cfg.mm3_per_mm("fill") / ext.mm3_per_unit
    fill_rate = units_per_mm * cfg.fill_speed_mm_s * 60.0
    retract_rate = ext.retract_speed_mm3_s / ext.mm3_per_unit * 60.0
    a_rate = 2.0 * max(fill_rate, retract_rate)
    a_accel = max(1.0, 4.0 * cfg.accel_mm_s2 * units_per_mm)

    L = [
        "# FluidNC config for the Pancake Bot ESP32. GENERATED from config/machine.json by",
        "# scripts/fluidnc_config.py - edit machine.json and regenerate rather than editing this file.",
        "# Before flashing: fill in every NO_PIN marked PINS (depends on the controller board) and every",
        "# value marked MEASURE. Upload as config.yaml (FluidNC web UI > Files, or $Xmodem/Receive=config.yaml",
        "# from FluidTerm), then restart the ESP32.",
        "name: Pancake Bot",
        "board: TBD",
        "",
        "stepping:",
        "  engine: RMT",
        "  idle_ms: 255              # 255 = motors stay powered, so the squared gantry never drifts",
        "  pulse_us: 2",
        "  dir_delay_us: 1",
        "  disable_delay_us: 0",
        "",
        "axes:",
        "  shared_stepper_disable_pin: NO_PIN",
        "",
        "  # X: one motor on the left Y carriage. Homes to the front-left stop.",
        "  x:",
        f"    steps_per_mm: {_f(XY_STEPS_PER_MM)}   # {FULL_STEPS} steps x {MICROSTEPS} microsteps / "
        f"{BELT_MM_PER_TURN:g} mm per turn",
        f"    max_rate_mm_per_min: {_f(xy_rate)}",
        f"    acceleration_mm_per_sec2: {_f(cfg.accel_mm_s2)}",
        f"    max_travel_mm: {_f(W)}",
        "    soft_limits: true        # refuses moves outside 0..max_travel after homing",
        "    homing:",
        f"      cycle: {xy_cycle}",
        "      positive_direction: false",
        "      mpos_mm: 0.000",
        "      seek_mm_per_min: 2000.000",
        "      feed_mm_per_min: 200.000",
        "      settle_ms: 250",
        *_motor("motor0", "limit_neg_pin"),
        "",
        "  # Y: one motor per side. A switch per motor lets FluidNC square the gantry on every $H.",
        "  y:",
        f"    steps_per_mm: {_f(XY_STEPS_PER_MM)}",
        f"    max_rate_mm_per_min: {_f(xy_rate)}",
        f"    acceleration_mm_per_sec2: {_f(cfg.accel_mm_s2)}",
        f"    max_travel_mm: {_f(H)}",
        "    soft_limits: true",
        "    homing:",
        f"      cycle: {xy_cycle}",
        "      positive_direction: false",
        "      mpos_mm: 0.000",
        "      seek_mm_per_min: 2000.000",
        "      feed_mm_per_min: 200.000",
        "      settle_ms: 250",
        *_motor("motor0", "limit_neg_pin", "                # left side"),
        *_motor("motor1", "limit_neg_pin", "                # right side: its own switch, for squaring"),
        "",
        *(_z_axis(cfg, z_home_mm) if z.enabled else [
            "  # No nozzle lift: Rev G5 fixes the nozzle to the X carriage, and the customer sets the robot's",
            f"  # height by hand so the tip hovers ~{z.draw_mm:g} mm above the pan floor (z.draw_mm), over the",
            "  # pan wall. " + ("So the pump takes the Z axis (gcode.extruder_axis)." if pump == "Z" else
                                "FluidNC still reports a Z position (motorless), so A keeps its place."),
            ""]),
        f"  # {pump}: batter pump. 1 unit = {ext.mm3_per_unit:g} mm3 of batter (extruder.mm3_per_unit). Never homed.",
        f"  {pump.lower()}:",
        f"    steps_per_mm: {_f(PUMP_STEPS_PER_UNIT)}    # MEASURE: run {pump} 10 units into a measuring cup",
        f"    max_rate_mm_per_min: {_f(a_rate)}",
        f"    acceleration_mm_per_sec2: {_f(a_accel)}",
        "    max_travel_mm: 1000.000",
        "    soft_limits: false       # the pump turns forever; its position only grows",
        "    homing:",
        "      cycle: 0",
        "      allow_single_axis: false",
        *_motor("motor0", None),
        "",
        "# Buttons on the robot. They act on the ESP32 directly, even if the Pi has frozen.",
        "control:",
        "  feed_hold_pin: NO_PIN       # PINS: Stop button. Pauses mid-stroke; nothing is lost",
        "  cycle_start_pin: NO_PIN     # PINS: Start button. Resumes after Stop",
        "  estop_pin: NO_PIN           # PINS: emergency stop. Also wire it to cut the motor power supply",
        "",
        "user_outputs:",
        "  digital0_pin: NO_PIN        # PINS: optional nozzle pinch valve (Rev G5 has none). M62 P0 opens,",
        "                              # M63 P0 closes; set gcode.valve_open / valve_close in machine.json to use it",
        "",
        "start:",
        "  must_home: true             # won't move after power-up until it has homed ($H)",
        "  check_limits: true",
        "",
    ]
    return "\n".join(L)
