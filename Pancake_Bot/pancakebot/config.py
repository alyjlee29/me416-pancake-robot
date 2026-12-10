"""Machine + process configuration.

Every number the ME team decides (travel, pump, pan, firmware, camera, ...)
lives here so the software never hard-codes hardware facts.
Load/save as JSON (config/machine.json).

Defaults describe the mechanical prototype (CAD state of 30 Nov 2026, shown on
the HMI's Mechanical motion tab): a 378.8 x 430.8 mm aluminium-rail frame on
four posts with telescoping legs (no base; rail tops 244-364 mm above the table),
a Cartesian gantry with one Y motor on each side and the X motor riding on the
left Y carriage, and a 10" pan centred under the frame. The X carriage is the
batter carriage (ME team's assembly, 3 Dec 2026: docs/x_carriage/README.md): a
peristaltic pump and a bottle hang under the beam, and a nozzle is fixed 207 mm
under the rail tops. There is no Z axis: the customer sets the robot's height by
hand so the nozzle hovers ~5-7 cm above the pan (ME team, 1 Dec 2026). Still
assumed: the pump's numbers (lag, mL per turn) and the camera mast.

Electronics (10 Dec 2026, after the MKS Gen L board failed): a laptop runs this app and
talks over a USB cable to an Arduino Mega with a CNC Shield V3 running grbl-Mega-5X (X, Y with
the A slot cloning it, and the pump on Z), and a USB webcam on the laptop looks down at the
pan. No Raspberry Pi, no ESP32, no Wi-Fi.

Machine coordinates (the G-code frame): origin = nozzle with both axes at their
front-left stops (home), +X to the right, +Y toward the back.
"""
from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config" / "machine.json"


@dataclass
class ExtruderConfig:
    # "pump" = the batter carriage: peristaltic pump on the X carriage, gravity-fed from the bottle hanging
    # behind the beam, straight down into a steel-tube nozzle. No shut-off valve: the pump reverses to stop drips.
    kind: str = "pump"
    # Batter volume moved per 1.0 unit of the dispenser axis in G-code.
    # Measure it: run the pump N units of its axis (gcode.extruder_axis) into a measuring cup and divide.
    # 5420 mm^3 per unit = one rotor turn, the theory from the final CAD (10 Dec): 2 x 608 rollers on a 19.5 mm
    # orbit in a Ø64 track squeeze a 3/8 x 1/4 in tube (it fits over the steel nozzle), centre line R 27.2 mm x
    # bore 31.7 mm^2. Real pumps give ~80-90% of theory. Change it together with gcode.pump_steps_per_unit.
    mm3_per_unit: float = 5420.0
    capacity_mm3: float = 145000.0  # bottle: 60 x 50 x 125 mm, <= 145 mL (assembly README)
    prime_mm3: float = 6.0          # pushed before each stroke (fills the nozzle)
    retract_mm3: float = 25.0       # pulled back after each stroke (pump reverses) - stops drips
    retract_speed_mm3_s: float = 300.0
    # > 0: every stroke turns the pump at this share of its top speed (gcode.pump_max_steps_s, the calibration
    # dots' rate), whatever the line needs, so batter streams; lines come out thicker. 0: pump each line's volume.
    stream_fraction: float = 0.0
    # The pump tubing stores a little pressurised batter (~tau x flow). Without a shut-off valve,
    # suck that volume back at each stroke end and push it back at the next start.
    pressure_relief: bool = True
    # Nominal flow dynamics used by the ILC learning filter. tau_s: a short outlet, an estimate until
    # `python scripts/sysid.py --save`. dead_s: ~0.11 s for the batter to fall 60 mm plus ~0.02 s in the
    # pump; the step test can't see it (it reads 0.02-0.1 s on simulated pumps with 0.13-0.2 s), so set it by hand.
    tau_s: float = 0.3
    dead_s: float = 0.13
    # Run the pump dead_s ahead of the nozzle, so batter lands where the nozzle is from the first mm.
    start_lead: bool = True
    # Line width the step test reaches with learning off / target (`scripts/sysid.py --save`).
    # Seeds the learner's flow bias so the first pancakes are close. 1.0 = not measured.
    steady_width_ratio: float = 1.0


@dataclass
class ZConfig:
    # No Z axis: the nozzle is fixed to the X carriage and the customer sets the
    # robot's height by hand. Its tip then stays `draw_mm` above the pan floor for every move,
    # which must clear the pan wall, because homing and park are outside the pan.
    enabled: bool = False           # True: a Z unit lifts the nozzle between strokes (G-code Z moves)
    draw_mm: float = 60.0           # nozzle height above the pan floor while dispensing (ME team: ~5-7 cm)
    travel_mm: float = 8.0          # with a Z unit: height for travel moves (clears fresh batter)
    clear_mm: float = 50.0          # with a Z unit: height to and from park, over the 40 mm pan wall
    speed_mm_s: float = 10.0


@dataclass
class GcodeConfig:
    # "grbl" = grbl-Mega-5X on the robot's Arduino Mega (firmware/grbl/README.md)
    # "marlin" = Marlin (E axis), for trying the software on a 3D-printer board
    dialect: str = "grbl"
    # Pump motor axis (Marlin always uses E). Z: the carriage has no nozzle lift, and the robot's GRBL has
    # only X, Y and Z. A nozzle lift would need a 4-axis controller, with the pump on A.
    extruder_axis: str = "Z"
    # The Arduino's USB port: /dev/cu.usbmodem1101 or, on a CH340 clone, /dev/cu.usbserial-110 (Mac),
    # /dev/ttyACM0 or /dev/ttyUSB0 (Linux), COM3 (Windows).
    # Empty: the app uses the Arduino it finds, if exactly one is plugged in.
    port: str = ""
    baudrate: int = 115200          # GRBL's speed
    valve_open: str = ""            # optional shut-off valve, e.g. "M8" (GRBL's coolant output: A3, the shield's CoolEn)
    valve_close: str = ""           # e.g. "M9"
    # GRBL homes X and Y to the front-left switches; never the pump. "" = no limit switches fitted yet:
    # the app only unlocks GRBL and takes the gantry's current position as the origin.
    home_cmd: str = "$H"
    # Measured on the robot. scripts/grbl_settings.py --apply writes these into the Arduino's GRBL
    # settings ($100-$102, $3, $5) together with the travel, speeds and homing above.
    x_steps_per_mm: float = 80.0        # 3200 steps per turn (A4988, all three jumpers: 1/16) / 40 mm (GT2, 20 teeth)
    y_steps_per_mm: float = 80.0        # both Y motors at 1/16 (Y: TMC2209, M0+M1; A: A4988, all three), same as X
    pump_steps_per_unit: float = 10740.0  # one rotor turn: 200 steps x 2 (Z jumper M0 only = 1/2 step) x 26.85 gearbox
    pump_max_steps_s: float = 3200.0     # pump top speed, jogs and calibration dots ($112): 480 motor RPM
    dir_invert_mask: int = 0            # flip an axis: 1 = X, 2 = both Y motors, 4 = pump
    limit_pins_invert: bool = False     # keep False: firmware edit 5 reads the NC X and Y switches; True inverts the empty pins too


@dataclass
class PanConfig:
    # The CAD's reference pan: 10" (254 mm) across the rim, 40 mm tall, straight 3 mm walls.
    rim_diameter_mm: float = 254.0
    flat_diameter_mm: float = 248.0     # flat cooking surface: the CAD pan's inside. A real 10" pan
                                        # with sloped walls has a smaller floor - measure yours
    wall_height_mm: float = 40.0
    detect: bool = True                 # find the pan with the camera before every pancake
    margin_mm: float = 10.0             # keep batter this far inside the flat surface


@dataclass
class CameraConfig:
    # The USB webcam on the laptop. A laptop's own camera is usually 0, so the webcam over the
    # pan is often 1: `python scripts/camera_check.py --list` saves a photo from each camera.
    index: int = 0
    width: int = 1280
    height: int = 960
    rectified_px_per_mm: float = 3.0
    # How much wider the camera reads a line than calipers measure it once cooked (mm); subtracted from
    # every width. `scripts/sysid.py --caliper --save` measures it. The simulated camera reads ~0.3 mm wide.
    width_bias_mm: float = 0.0
    # How camera pixels are tied to machine millimetres:
    #   "dots"    - one-time: the machine dispenses 9 batter dots at known spots (no markers needed)
    #   "markers" - ArUco fiducials fixed around the cooking area, re-solved every frame
    calibration: str = "dots"
    aruco_dict: str = "DICT_4X4_50"
    marker_size_mm: float = 30.0
    # around the pan, far enough from its rim that its wall doesn't hide them from the camera behind it
    marker_centers_mm: dict = field(default_factory=lambda: {
        "0": [-30.0, -15.0], "1": [200.0, -15.0],
        "2": [200.0, 285.0], "3": [-30.0, 285.0]})


@dataclass
class MachineConfig:
    # X, Y nozzle travel: the clear travel, X -85..+90 and Y -145..+145 mm from the middle (collision checks in
    # 5 mm steps; X: scripts/carriage_model.py --travel), counted from the front-left stops
    workspace_mm: tuple = (175.0, 288.0)         # both measured end to end after homing on the robot (10 Dec)
    pancake_center_mm: tuple = (85.0, 145.0)      # the nozzle with both axes in the middle; the camera refines it
    default_diameter_mm: float = 150.0
    min_diameter_mm: float = 80.0
    # Must fit the pan floor and the X travel: only 85 mm of travel left of the pan centre,
    # so a 160 mm pancake (+ half a bead) leaves ~2 mm for a pan placed off-centre to the left.
    max_diameter_mm: float = 160.0
    line_width_mm: float = 3.5                    # target bead width for detail lines/text
    fill_width_mm: float = 6.0                    # target bead width for fills / pancake base
    bead_height_mm: float = 1.5                   # nominal bead height (flow model)
    min_cap_height_mm: float = 13.0               # smallest legible letter for this bead
    max_cap_height_mm: float = 34.0
    draw_speed_mm_s: float = 20.0
    fill_speed_mm_s: float = 30.0
    travel_speed_mm_s: float = 100.0
    accel_mm_s2: float = 800.0
    mirror_for_flip: bool = True                  # art is drawn mirrored, then flipped
    # Seconds to wait after each shade layer so it browns darker than the next one.
    layer_dwell_s: dict = field(default_factory=lambda: {"dark": 30.0, "medium": 12.0, "light": 0.0})
    park_mm: tuple = (0.0, 0.0)                   # photos are taken here: the home corner, opposite the camera at the back
    extruder: ExtruderConfig = field(default_factory=ExtruderConfig)
    z: ZConfig = field(default_factory=ZConfig)
    gcode: GcodeConfig = field(default_factory=GcodeConfig)
    pan: PanConfig = field(default_factory=PanConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)

    # ---------- persistence ----------
    def to_dict(self) -> dict:
        return asdict(self)

    @classmethod
    def from_dict(cls, d: dict) -> "MachineConfig":
        d = dict(d)
        subs = {"extruder": ExtruderConfig, "z": ZConfig, "gcode": GcodeConfig, "pan": PanConfig,
                "camera": CameraConfig}
        kw = {}
        for name, sub in subs.items():
            known = {f.name for f in fields(sub)}
            kw[name] = sub(**{k: v for k, v in d.pop(name, {}).items() if k in known})
        known = {f.name for f in fields(cls)}
        for k in ("workspace_mm", "pancake_center_mm", "park_mm"):
            if k in d:
                d[k] = tuple(d[k])
        return cls(**kw, **{k: v for k, v in d.items() if k in known})

    def save(self, path: Path = CONFIG_PATH) -> None:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(self.to_dict(), indent=2))

    @classmethod
    def load(cls, path: Path = CONFIG_PATH) -> "MachineConfig":
        if path.exists():
            return cls.from_dict(json.loads(path.read_text()))
        return cls()

    # ---------- derived ----------
    def width_for(self, role: str) -> float:
        return self.fill_width_mm if role == "fill" else self.line_width_mm

    def speed_for(self, role: str) -> float:
        return self.fill_speed_mm_s if role == "fill" else self.draw_speed_mm_s

    def mm3_per_mm(self, role: str = "line") -> float:
        """Nominal batter volume per mm of path for the target bead."""
        return self.width_for(role) * self.bead_height_mm

    def pump_top_mm3_s(self) -> float:
        """Batter flow at the pump's top speed (gcode.pump_max_steps_s): the calibration dots' rate."""
        return self.gcode.pump_max_steps_s / self.gcode.pump_steps_per_unit * self.extruder.mm3_per_unit

    def pump_lead_s(self) -> float:
        """How far the pump runs ahead of the nozzle (s). Not with a shut-off valve: the valve sets the timing."""
        return self.extruder.dead_s if self.extruder.start_lead and not self.gcode.valve_open else 0.0

    def max_pancake_for_pan(self) -> float:
        return self.pan.flat_diameter_mm - 2 * self.pan.margin_mm
