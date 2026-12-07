# GRBL on the robot's Arduino

The robot's motion controller is an **Arduino Uno with a CNC Shield V3**, running **GRBL 1.1h**. The laptop
runs the app and sends G-code to it over the USB cable. A USB webcam on the laptop watches the pan.

GRBL on the Uno has three axes: **X**, **Y** and **Z**. The batter carriage has no nozzle lift, so the batter pump runs on Z.
How the motors, switches and buttons are wired is still **TODO** (section 2).

## 1. Flash GRBL with two edits (once)

Stock GRBL won't work on this robot. It homes Z first, and here Z is the batter pump, so homing would pump
batter until it gave up. It also puts the whole travel below zero, which the app's G-code doesn't expect.
The app checks the build when it connects and won't home a stock GRBL. It can only see edit 2, so make both.

1. Download GRBL 1.1h from <https://github.com/gnea/grbl/releases> (*Source code (zip)*) and unzip it.
2. In the Arduino IDE: *Sketch → Include Library → Add .ZIP Library…* and pick the `grbl` folder **inside**
   the unzipped folder (the one that holds `config.h`).
3. Open that library's `config.h` (in your Arduino folder: `libraries/grbl/config.h`) and make these two edits:

   ```c
   // Edit 1. Home X and Y together and never Z: Z is the batter pump.
   #define HOMING_CYCLE_0 ((1<<X_AXIS)|(1<<Y_AXIS))   // was (1<<Z_AXIS)
   // #define HOMING_CYCLE_1 ((1<<X_AXIS)|(1<<Y_AXIS))  // comment this line out

   // Edit 2. The home switches are the origin, so the travel is 0..175 x 0..290 mm like the app's G-code.
   #define HOMING_FORCE_SET_ORIGIN                     // remove the // in front of it
   ```

4. *File → Examples → grbl → grblUpload*, choose *Arduino Uno* and its port, and press *Upload*.

To check the build, open the Serial Monitor at 115200 baud and send `$I`. The `[OPT:...]` line must contain
a `Z` (for example `[OPT:VZ,15,128]`). Close the Serial Monitor afterwards, because only one program can use
the port at a time.

## 2. Wiring: TODO

> **TODO: fill this in from the wiring schematic.** No pins are decided yet. Still to write down:
>
> * which driver each motor is on: X, the two Y motors, the batter pump
> * whether the two Y motors share one driver output, or GRBL drives them separately (see below)
> * where the X and Y home switches connect, how many Y switches there are, and whether they are normally
>   open or normally closed
> * where the Stop, Start and E-stop buttons connect, if they go to the Arduino at all
> * the stepper drivers (A4988, DRV8825, ...) and their microstepping jumpers

GRBL decides which Arduino pin does what in its own source (`cpu_map.h`). Nothing in section 1 changes a pin:
the two `config.h` edits only change homing. So once the schematic is ready, check it against GRBL's pin map
for the Uno. If it uses other pins, the wiring or `cpu_map.h` has to change before flashing.

Whatever the pins, the app expects:

* the batter pump on GRBL's **Z** axis, with no switch (it never homes)
* home switches for **X and Y**, at the **front-left** corner
* both Y motors turning the same way. Check this before the first long move: jog Y a few millimetres with the
  belts off, or watch closely
* 1/16 microstepping, which `machine.json` assumes: 80 steps/mm for X and Y (GT2 belt, 20-tooth pulleys) and
  3200 steps per pump turn. With other drivers or jumpers, scale `gcode.xy_steps_per_mm` and
  `gcode.pump_steps_per_unit`

### A gantry that squares itself (TODO: depends on the wiring)

With one Y switch, square the gantry by hand once. `$1=255` keeps the motors powered, so it stays square.
With a switch on each side of Y, GRBL 1.1h can square the gantry at every homing (`ENABLE_DUAL_AXIS` in
`config.h`). That option moves pins, so its `config.h` edits get written here once the wiring is known.

## 3. Write the settings (once, and whenever machine.json changes)

GRBL keeps its settings (travel, speeds, homing, steps/mm) in the Arduino's memory. The values come from
`config/machine.json`. [`settings.txt`](settings.txt) shows them with comments. Write them with:

```bash
.venv/bin/python scripts/grbl_settings.py --apply --port /dev/cu.usbmodem1101   # Mac
.venv/bin/python scripts/grbl_settings.py --apply --port /dev/ttyACM0           # Linux
.venv\Scripts\python scripts\grbl_settings.py --apply --port COM3               # Windows
```

Leave out `--port` if only one Arduino is plugged in. Close the app first, or switch it to *Simulation*.
The script reads the settings back to check them. The app also compares them every time it connects, and
it warns you if they differ from `machine.json`.

Things you measure on the robot go in `machine.json`, not in the Arduino: run `scripts/grbl_settings.py`
again after changing them.

| Measured | In `machine.json` | GRBL |
|---|---|---|
| An axis runs backwards | `gcode.dir_invert_mask`: add 1 for X, 2 for Y, 4 for the pump | `$3` |
| A 100 mm square comes out the wrong size | `gcode.xy_steps_per_mm` × 100 / measured size | `$100`, `$101` |
| Pump: steps per G-code unit | `gcode.pump_steps_per_unit`, together with `extruder.mm3_per_unit` | `$102` |
| Normally-closed switches | `gcode.limit_pins_invert: true` | `$5` |

**Before the limit switches are fitted**, set `gcode.home_cmd` to `""` and write the settings again. Homing and
soft limits are then off. The app only unlocks GRBL and takes the gantry's position as the origin, so push the
gantry to the front-left corner by hand before you connect.

**If you use a G-code sender** (Universal Gcode Sender, CNCjs) for bring-up, don't press its *zero* buttons.
They store a work offset in GRBL, and every pancake would then be shifted. To clear one, send
`G10 L2 P1 X0 Y0 Z0` and `G92.1`.

## What GRBL does, and what the laptop does

The laptop plans every pancake, runs the camera and does all the learning. GRBL owns the machine's own safety,
so it still works if the laptop crashes, the cable comes out or a bad line is sent:

* **Homing** (`$H`): X and Y go to the front-left switches. After power-up GRBL won't move until it has homed.
  The app homes it before its first move, and again after any alarm or Stop. It never unlocks it with `$X`.
* **Soft limits:** GRBL refuses any move outside the travel in `machine.json`. This is a second check behind
  the app's own. After a limit alarm GRBL ignores everything until it is reset, so the app resets it before
  it homes again.
* **Buttons** (if they are wired to the Arduino; TODO, section 2): *Stop* pauses and *Start* resumes; the app waits for as long as it is paused. *E-stop* resets
  GRBL. If that happens mid-move, the app ends the job with a message and homes again next time.
* **No valve** on the batter carriage, so the pump reverses to stop drips. A pinch valve could go on GRBL's coolant output
  (pin TODO, section 2): set `gcode.valve_open` to `M8` and `gcode.valve_close` to `M9`.
