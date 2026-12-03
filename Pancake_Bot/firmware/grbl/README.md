# GRBL on the robot's Arduino

The robot's motion controller is an **Arduino Uno with a CNC Shield V3**, running **GRBL 1.1h**. The laptop
runs the app and sends G-code to it over the USB cable. A USB webcam on the laptop watches the pan.

GRBL on the Uno has three axes: **X**, **Y** and **Z**. Rev G5 has no nozzle lift, so the batter pump runs on Z.
The two Y motors share the Y output.

## 1. Flash GRBL with two edits (once)

Stock GRBL won't work on this robot. It homes Z first, and here Z is the batter pump, so homing would pump
batter until it gave up. It also puts the whole travel below zero, which the app's G-code doesn't expect.
The app checks the build when it connects and won't home a stock GRBL.

1. Download GRBL 1.1h from <https://github.com/gnea/grbl/releases> (*Source code (zip)*) and unzip it.
2. In the Arduino IDE: *Sketch → Include Library → Add .ZIP Library…* and pick the `grbl` folder **inside**
   the unzipped folder (the one that holds `config.h`).
3. Open that library's `config.h` (in your Arduino folder: `libraries/grbl/config.h`) and make these two edits:

   ```c
   // Edit 1. Home X and Y together and never Z: Z is the batter pump.
   #define HOMING_CYCLE_0 ((1<<X_AXIS)|(1<<Y_AXIS))   // was (1<<Z_AXIS)
   // #define HOMING_CYCLE_1 ((1<<X_AXIS)|(1<<Y_AXIS))  // comment this line out

   // Edit 2. The home switches are the origin, so the travel is 0..225 x 0..290 mm like the app's G-code.
   #define HOMING_FORCE_SET_ORIGIN                     // remove the // in front of it
   ```

4. *File → Examples → grbl → grblUpload*, choose *Arduino Uno* and its port, and press *Upload*.

To check the build, open the Serial Monitor at 115200 baud and send `$I`. The `[OPT:...]` line must contain
a `Z` (for example `[OPT:VZ,15,128]`). Close the Serial Monitor afterwards, because only one program can use
the port at a time.

## 2. Wire the CNC Shield V3

| Shield | Connect |
|---|---|
| X driver | X motor (it rides on the left Y carriage) |
| Y driver | left Y motor |
| A driver | right Y motor. Set the two clone jumpers next to the A driver to **Y** (STEP and DIR), so it copies the Y motor |
| Z driver | batter pump motor |
| X end-stop pins (D9) | X home switch, at the left end of the X beam |
| Y end-stop pins (D10) | Y home switch, at the front |
| Hold (A1) | **Stop** button: pauses mid-stroke, nothing is lost |
| Resume (A2) | **Start** button: carries on after Stop |
| Abort (A0) | **E-stop**: GRBL stops and resets. Also wire the E-stop to cut the motors' power supply |

* Switches and buttons are **normally open, between the pin and GND**. GRBL uses the Uno's internal pull-ups.
  For normally-closed limit switches, set `gcode.limit_pins_invert` to `true`.
* Microstepping: with A4988 drivers and all three jumpers under each driver fitted (1/16 steps), the numbers in
  `machine.json` are right: 80 steps/mm for X and Y (GT2 belt, 20-tooth pulleys), and 3200 steps per pump turn.
  DRV8825 drivers with all three jumpers fitted run 1/32 steps, so double `gcode.xy_steps_per_mm` and
  `gcode.pump_steps_per_unit`.
* **Before the first long move**, check that both Y motors turn the same way. Jog Y a few millimetres with the
  belts off, or watch closely. If the right one turns backwards, swap one coil pair in its cable.
* With one Y switch, square the gantry by hand once. `$1=255` keeps the motors powered, so it stays square.

### Optional: a gantry that squares itself

GRBL 1.1h can home each Y motor to its own switch. This is what the old ESP32 design did. Make these extra
edits to `config.h` before step 1.4:

```c
#define ENABLE_DUAL_AXIS                        // remove the //
#define DUAL_AXIS_SELECT  Y_AXIS                // was X_AXIS
// #define DUAL_AXIS_CONFIG_PROTONEER_V3_51     // comment out
#define DUAL_AXIS_CONFIG_CNC_SHIELD_CLONE       // remove the //
// #define VARIABLE_SPINDLE                     // comment out: this shield layout can't have it (no spindle here anyway)
```

Then move the A driver's two clone jumpers from Y to **D12 / D13**, and wire the right Y switch to the shield's
**Z end-stop pins**. Z has no switch of its own, because it is the pump. Both Y switches must trigger when the
gantry is square.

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
* **Buttons:** *Stop* pauses and *Start* resumes; the app waits for as long as it is paused. *E-stop* resets
  GRBL. If that happens mid-move, the app ends the job with a message and homes again next time.
* **No valve** on Rev G5, so the pump reverses to stop drips. A pinch valve could go on GRBL's coolant pin
  (A3, labelled *CoolEn*; A4 with the self-squaring build): set `gcode.valve_open` to `M8` and
  `gcode.valve_close` to `M9`.
