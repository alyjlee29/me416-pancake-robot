# GRBL on the robot's MKS Gen L

The robot's motion controller is an **MKS Gen L V1.0** (an ATmega2560 board, like an Arduino Mega, with five
stepper sockets and a CH340 USB chip), running **[grbl-Mega-5X](https://github.com/fra589/grbl-Mega-5X)**, the
community's GRBL for the Mega 2560. The laptop runs the app and sends G-code to it over the USB cable. A USB
webcam on the laptop watches the pan.

The team's MKS test sketches (`ME360_Code`, `XandYMotorsTest`, 6 Dec) fixed which motor is on which socket:

| Socket | Motor | GRBL axis | G-code letter |
|---|---|---|---|
| X | X (rides on the left Y carriage) | 1 | X |
| Y | Y motor on the Y socket | 2 | Y |
| Z | second Y motor | 3, a clone of Y | Y |
| E0 | none | 4 | A (unused) |
| E1 | batter pump | 5 | Z |

The batter carriage has no nozzle lift, so the app's G-code calls the pump Z. Flashing GRBL replaces the
test sketches; upload them again from the Arduino IDE if you need them.

## 1. Flash grbl-Mega-5X with three edits (once)

Stock grbl-Mega-5X calls the sockets X, Y, Z, A, B and homes the Z socket first. On this robot that is one of
the two Y motors, so it would twist the gantry, and every pump move would turn a Y motor.

1. Download <https://github.com/fra589/grbl-Mega-5X> (*Code → Download ZIP*) and unzip it. These edits were
   checked against version 1.2i.20260521.
2. If you installed GRBL for the Uno before, delete `libraries/grbl` in your Arduino folder first: both are
   called `grbl`.
3. In the Arduino IDE: *Sketch → Include Library → Add .ZIP Library…* and pick the `grbl` folder **inside**
   the unzipped folder (the one that holds `config.h`).
4. Open that library's `config.h` (`libraries/grbl/config.h`) and make these edits. Leave `N_AXIS 5` as it is.

   ```c
   // Edit 1. Axis names: the Z socket is the second Y motor (a clone of Y); E1 is the pump, called Z.
   #define AXIS_3_NAME 'Y'   // was 'Z'
   #define AXIS_5_NAME 'Z'   // was 'B'

   // Edit 2. In the "#elif N_AXIS == 5" homing block: X and both Y motors together, never the pump.
   #define HOMING_CYCLE_0 ((1<<AXIS_1)|(1<<AXIS_2)|(1<<AXIS_3))   // was (1<<AXIS_3)
   // #define HOMING_CYCLE_1 ((1<<AXIS_1)|(1<<AXIS_2))           // comment this line out

   // Edit 3. The home switches are the origin, so the travel is 0..175 x 0..290 mm like the app's G-code.
   #define HOMING_FORCE_SET_ORIGIN                               // remove the // in front of it
   ```

5. *File → Examples → grbl → grblUpload*. Pick *Tools → Board → Arduino Mega or Mega 2560* and the board's port
   (`/dev/cu.usbserial-…` on a Mac, `COMx` on Windows), then press *Upload*.
6. Open the Serial Monitor at 115200 baud with *Newline* line endings. Send `$RST=*` (grbl-Mega-5X needs it
   after an axis change), then `$I`. It must print `[AXS:5:XYYAZ]`, and its `[OPT:...]` line must contain a
   `Z`. Close the Serial Monitor afterwards: only one program can use the port at a time.

The app reads `$I` whenever it connects. With other axes it sends nothing, and without the `Z` it won't home.
It can't see edit 2, so make all three.

## 2. Wiring

Motor sockets come from the test sketches. Switch and button pins are where grbl-Mega-5X reads them (its
RAMPS pin map, which the MKS Gen L follows).

* **Motors:** X socket = X, Y and Z sockets = the two Y motors, E1 = pump, E0 empty. Both sketches use 3200
  steps per turn on X and Y (1/16 microstepping), so `machine.json` has 80 steps/mm (GT2 belt, 20-tooth
  pulleys). For the pump, `ME360_Code` uses 6400 steps per turn; that is `gcode.pump_steps_per_unit` until
  section 4 checks it.
* **Home switches**, normally open, to GND, at the **front-left**: X-min (D3) for X, Y-min (D14) for the Y
  socket's motor and Z-min (D18) for the Z socket's motor. With one switch per side, each Y motor stops at
  its own switch, so the gantry squares itself at every homing. With a single Y switch, wire it to both
  Y-min and Z-min. Stay with normally-open switches: with `$5=1` grbl-Mega-5X also reads the empty max pins
  as pressed.
* **Buttons** (optional, to GND): E-stop → A9 (reset), Stop → A10 (feed hold), Start → A11 (cycle start).
  A12 is the safety door: leave it unconnected. Wire the E-stop to cut motor power too.
* **Unplug the ME360 joystick.** Its A11 and A12 are GRBL's Start and door pins, and its button on D19 is
  the second Y motor's max switch.
* **Valve** (optional): GRBL's coolant output is D10 (`M8` / `M9`).

> **TODO: check against the wiring schematic** once it exists: the drivers and their microstepping jumpers
> (the pump's above all), how many Y switches, and whether the buttons are fitted.

**Both Y motors must pull the same way.** `XandYMotorsTest` drove them with the same direction signal,
`ME360_Code` reversed the Z socket, and only one Y belt was on in the test video. Check before the first long
move: with the belts off, jog Y (section 4) and watch both pulleys. If they turn opposite ways along the
rails, add 4 to `gcode.dir_invert_mask` and write the settings again.

## 3. Write the settings (once, and whenever machine.json changes)

GRBL keeps its settings (travel, speeds, homing, steps/mm) in the board's memory. The values come from
`config/machine.json`. [`settings.txt`](settings.txt) shows them with comments. Write them with:

```bash
.venv/bin/python scripts/grbl_settings.py --apply --port /dev/cu.usbserial-110   # Mac
.venv/bin/python scripts/grbl_settings.py --apply --port /dev/ttyUSB0            # Linux
.venv\Scripts\python scripts\grbl_settings.py --apply --port COM3                # Windows
```

Leave out `--port` if only one board is plugged in. Close the app first, or switch it to *Simulation*.
The script reads the settings back to check them. The app also compares them every time it connects, and
it warns you if they differ from `machine.json`.

Things you measure on the robot go in `machine.json`, not in the board: run `scripts/grbl_settings.py`
again after changing them.

| Measured | In `machine.json` | GRBL |
|---|---|---|
| A motor runs backwards | `gcode.dir_invert_mask`: add 1 for X, 2 for the Y socket's motor, 4 for the Z socket's, 16 for the pump | `$3` |
| A 100 mm square comes out the wrong size | `gcode.xy_steps_per_mm` × 100 / measured size | `$100`–`$102` |
| Pump: steps per G-code unit | `gcode.pump_steps_per_unit`, together with `extruder.mm3_per_unit` | `$104` |
| Normally-closed switches | `gcode.limit_pins_invert: true` (see section 2 first) | `$5` |

**Before the limit switches are fitted**, set `gcode.home_cmd` to `""` and write the settings again. Homing and
soft limits are then off. The app only unlocks GRBL and takes the gantry's position as the origin, so push the
gantry to the front-left corner by hand before you connect.

**If you use a G-code sender** (Universal Gcode Sender, CNCjs) for bring-up, don't press its *zero* buttons.
They store a work offset in GRBL, and every pancake would then be shifted. To clear one, send
`G10 L2 P1 X0 Y0 Z0` and `G92.1`. Never send `$HZ`: Z is the pump, and it would pump until it gave up
looking for a switch.

## 4. First motion test

This repeats the test video through GRBL. Use the bring-up settings (`gcode.home_cmd` = `""`, written as in
section 3), push the gantry to the middle, and send these lines in the Serial Monitor:

```text
$X                    unlock (only for bring-up: no switches yet)
$J=G91 Y50 F1500      gantry 50 mm back, both Y motors
$J=G91 Y-50 F1500     and forward again
$J=G91 X30 F1500      X carriage 30 mm right
$J=G91 X-30 F1500     and back
$J=G91 Z1 F6          pump: exactly one turn, over 10 s
```

Each line must move what it says, as far as it says. If one doesn't, fix it with the table in section 3.

## What GRBL does, and what the laptop does

The laptop plans every pancake, runs the camera and does all the learning. GRBL owns the machine's own safety,
so it still works if the laptop crashes, the cable comes out or a bad line is sent:

* **Homing** (`$H`): X and both Y motors go to the front-left switches. After power-up GRBL won't move until it
  has homed. The app homes it before its first move, and again after any alarm or Stop. It never unlocks it
  with `$X`.
* **Soft limits:** GRBL refuses any X or Y move outside the travel in `machine.json`. This is a second check
  behind the app's own. The pump has none (`$134=0`). After a limit alarm GRBL ignores everything until it is
  reset, so the app resets it before it homes again.
* **Buttons** (if fitted, section 2): *Stop* pauses and *Start* resumes; the app waits for as long as it is
  paused. *E-stop* resets GRBL. If that happens mid-move, the app ends the job with a message and homes again
  next time.
* **No valve** on the batter carriage, so the pump reverses to stop drips. A pinch valve could go on D10:
  set `gcode.valve_open` to `M8` and `gcode.valve_close` to `M9`.
