# GRBL on the robot's Arduino

The robot's motion controller is an **Arduino Mega 2560 with a CNC Shield V3** (a Protoneer V3.00 clone), running
**grbl-Mega-5X** with the shield's pin map. X, A and the pump run on the kit's A4988 drivers, Y on a TMC2209 (Y's A4988 died,
10 Dec). It replaced the MKS Gen L, which failed on 9 Dec, and then the Uno (10 Dec). The laptop runs
the app and sends G-code to it over the USB cable. A USB webcam on the laptop watches the pan.

The shield plugs onto the Mega's first headers just as on an Uno; the Mega's long end stays free. This build has
three axes. The shield's A slot copies Y's step and direction pins (jumpers, section 2), so the two Y motors move
as one:

| Shield slot | Motor | G-code letter |
|---|---|---|
| X | X (rides on the left Y carriage) | X |
| Y | one Y motor | Y |
| A | the other Y motor, a clone of Y | Y |
| Z | batter pump | Z |

The batter carriage has no nozzle lift, so the app's G-code calls the pump Z.

## 1. Flash grbl-Mega-5X with the shield's pin map (once)

GRBL 1.1h only runs on the Uno's chip. grbl-Mega-5X runs on the Mega but only knows RAMPS pins, and stock it homes Z
first (the pump, so it would pump until it gave up), puts the travel below zero, and reads the switches as normally open.

1. Download grbl-Mega-5X from <https://github.com/fra589/grbl-Mega-5X> (*Code → Download ZIP*; checked at
   1.2i.20260521) and unzip it.
2. Move any other `grbl` library out of your Arduino folder (`libraries/grbl` → e.g. `~/Documents/grbl-1.1h-Uno`):
   they are all called `grbl`.
3. In the Arduino IDE: *Sketch → Include Library → Add .ZIP Library…* and pick the `grbl` folder **inside**
   the unzipped folder (the one that holds `config.h`).
4. Copy [`cpu_map_cnc_shield.h`](cpu_map_cnc_shield.h) from this folder into that library (`libraries/grbl/`), and
   add one line to its `cpu_map.h`, under `#define cpu_map_h`:

   ```c
   #include "cpu_map_cnc_shield.h"
   ```

5. Open the library's `config.h` and make these five edits:

   ```c
   // Edit 1. The shield's pins, not RAMPS's.
   #define CPU_MAP_2560_CNC_SHIELD_V3                  // was CPU_MAP_2560_RAMPS_BOARD

   // Edit 2. Three axes: X, Y (the A slot clones it) and Z = the pump.
   #define N_AXIS 3                                    // was 5

   // Edit 3. Home X and Y together and never Z: Z is the batter pump. In the "Classic 3 axis" block:
   #define HOMING_CYCLE_0 ((1<<AXIS_1)|(1<<AXIS_2))    // was (1<<AXIS_3)
   // #define HOMING_CYCLE_1 ((1<<AXIS_1)|(1<<AXIS_2)) // comment this line out

   // Edit 4. The home switches are the origin, so the travel is 0..175 x 0..288 mm like the app's G-code.
   #define HOMING_FORCE_SET_ORIGIN                     // remove the // in front of it

   // Edit 5. The X and Y switches are normally closed (section 2). $5=1 would also flip the empty pins.
   #define INVERT_MIN_LIMIT_PIN_MASK ((1<<AXIS_1) | (1<<AXIS_2))   // remove the //, drop AXIS_3
   ```

6. *File → Examples → grbl → grblUpload*, choose *Tools → Board → Arduino Mega or Mega 2560* and its port, and press
   *Upload* (36.5 KB, test-compiled 10 Dec).
7. Open the Serial Monitor at 115200 baud with *Newline* line endings and send `$RST=*` (clears old settings), then
   `$I`. It must print `[AXS:3:XYZ]` and an `[OPT:...]` line that contains a `Z`. Close the Serial Monitor
   afterwards: only one program can use the port at a time.

The app reads `$I` whenever it connects. It refuses a build whose axes aren't `XYZ` and won't home one without the
`Z`. It can't see edits 3 and 5, so make all five.

## 2. Wiring the CNC Shield V3

**Power off (12 V and USB) before plugging anything in or out.** A driver dies if its motor is unplugged under
power, or if it sits the wrong way round: its EN pin goes at the shield's EN mark.

* **Drivers and microstepping:** the M0, M1 and M2 jumpers under each driver.
  * X and A (A4988): all three = 1/16, the 80 steps/mm in `machine.json` (GT2 belt, 20-tooth pulleys). M0 only
    would move 8 times too far.
  * Y (TMC2209): M0 and M1 only = 1/16. It must match A: both Y motors share one step signal.
  * Z (pump): M0 only = 1/2 step, as the working pump test sketch ran. `gcode.pump_steps_per_unit` is still to
    measure (section 4).
  * Any other TMC2209: M0 and M1 only (1/16). It turns the other way from an A4988 for the same wiring.
* **Motor current:** set each driver's potentiometer before the first move. A4988 with the usual R100
  resistors: Vref = 0.8 × the motor current. TMC2209: Vref = 1.41 × the current (rms);
  about 1.25 × the A slot's A4988 Vref gives both Y motors the same current.
* **A = clone of Y:** the 4 × 4 pin block on the shield's left edge, above the 12–36 V terminal (rows X, Y, Z,
  D12/D13; inner columns `A.STP`, `A.DIR`). Two caps lying flat on the **Y** row: Y step → `A.STP` (left pair),
  `A.DIR` ← Y dir (right pair). Without them the A motor holds but never steps.
* **Home switches:** two, **normally closed**, at the **front-left** next to the motors: X on the `X-` pins (D9),
  Y on the `Y-` pins (D10), on whichever side the Y switch was. Each pair is signal + GND: the switch's C and NC
  go on them either way round (the MKS's 3-pin plugs: use only the S and GND wires). `X+` and `Y+` are the same
  pins: leave them empty. Leave `Z+`/`Z-` (D11) empty too.
  Edit 5 reads the two switches as NC, so `$5` stays 0. A broken wire reads as pressed. Check with `?` in the
  Serial Monitor: no `Pn:` field with nothing pressed, then `Pn:X` or `Pn:Y` while you hold a switch.
  One Y switch doesn't square the gantry: square it by hand with the power off.
* **Buttons** (optional, to GND) go on the **Mega's** analog header, not the shield: E-stop → A9, Stop → A10,
  Start → A11. The shield's `Abort` / `Hold` / `Resume` pins (A0-A2) do nothing on a Mega: they have no pin-change
  interrupt. Wire the E-stop to cut motor power too. Leave the shield's `E-STOP` pins empty: they reset the whole Arduino.
* **Valve** (optional): GRBL's coolant output is `CoolEn` (A3): `M8` / `M9`.

**+X must point right and +Y back, away from the switches, and both Y motors must pull the same way.** The
directions depend on how the plugs sit, so check them before the first homing: with the belts off, jog
(section 4) and watch the pulleys. X or both Y motors backwards: add 1 (X) or 2 (Y) to `gcode.dir_invert_mask`
and write the settings again. Only one Y motor backwards (expect it: Y's TMC2209 turns the other way from A's
A4988): power off and turn the A motor's plug round (`$3` can't flip one Y motor alone).

## 3. Write the settings (once, and whenever machine.json changes)

GRBL keeps its settings (travel, speeds, homing, steps/mm) in the Arduino's memory. The values come from
`config/machine.json`. [`settings.txt`](settings.txt) shows them with comments. Write them with:

```bash
.venv/bin/python scripts/grbl_settings.py --apply --port /dev/cu.usbmodem1101   # Mac (a CH340 clone: /dev/cu.usbserial-…)
.venv/bin/python scripts/grbl_settings.py --apply --port /dev/ttyACM0           # Linux (a CH340 clone: /dev/ttyUSB0)
.venv\Scripts\python scripts\grbl_settings.py --apply --port COM3               # Windows
```

Leave out `--port` if only one Arduino is plugged in. Close the app first, or switch it to *Simulation*.
The script reads the settings back to check them. The app also compares them every time it connects, and
it warns you if they differ from `machine.json`.

Things you measure on the robot go in `machine.json`, not in the Arduino: run `scripts/grbl_settings.py`
again after changing them.

| Measured | In `machine.json` | GRBL |
|---|---|---|
| An axis runs backwards | `gcode.dir_invert_mask`: add 1 for X, 2 for Y (both motors), 4 for the pump | `$3` |
| An axis moves the wrong distance | `gcode.x_steps_per_mm` (X) or `gcode.y_steps_per_mm` (Y) × commanded / measured | `$100`, `$101` |
| Pump: steps per G-code unit | `gcode.pump_steps_per_unit`, together with `extruder.mm3_per_unit` | `$102` |
| Pump too slow to jog or prime | `gcode.pump_max_steps_s` (steps per second) | `$112` |

**Before the limit switches are fitted**, set `gcode.home_cmd` to `""` and write the settings again. Homing and
soft limits are then off. The app only unlocks GRBL and takes the gantry's position as the origin, so push the
gantry to the front-left corner by hand before you connect.

**If you use a G-code sender** (Universal Gcode Sender, CNCjs) for bring-up, don't press its *zero* buttons.
They store a work offset in GRBL, and every pancake would then be shifted. To clear one, send
`G10 L2 P1 X0 Y0 Z0` and `G92.1`.

## 4. First motion test

Use the bring-up settings (`gcode.home_cmd` = `""`, written as in section 3), push the gantry to the middle, and
send these lines in the Serial Monitor:

```text
$X                    unlock (only for bring-up: no switches yet)
$J=G91 Y50 F1500      gantry 50 mm back, both Y motors
$J=G91 Y-50 F1500     and forward again
$J=G91 X30 F1500      X carriage 30 mm right
$J=G91 X-30 F1500     and back
$J=G91 Z1 F6          pump: exactly one turn, over 10 s
```

`error:15` on a `+` jog means the section 3 settings aren't on the Arduino yet: after `$RST=*` GRBL's defaults
put the whole travel below zero. Each line must move what it says, as far as it says. If one doesn't, fix it with section 2 or the table in
section 3. Then write the real settings (`gcode.home_cmd` = `"$H"`) and send `$H`: both axes must head for
their switches.

## 5. Move it by hand from any laptop

The firmware and settings live on the Arduino, so nothing needs installing beyond the Arduino IDE. Don't press
*Upload*: that replaces GRBL with whatever sketch is open.

1. With the 12 V off, push the gantry to the **front-left corner**. Then turn the 12 V on and plug in the USB.
2. Arduino IDE: *Tools → Port* → the Arduino's port (`/dev/cu.usbmodem…` or `/dev/cu.usbserial-…`, `COMx`).
   Open the Serial Monitor at 115200 baud with *Newline*.
3. Send `$H` if the switches are wired, otherwise `$X`. Either way that corner is now 0, 0.
4. Jog. `+Y` = back, `+X` = right, the pump is `Z` (1 = one turn):

   ```text
   $J=G91 Y50 F1500      50 mm back (both Y motors)
   $J=G91 Y-50 F1500     50 mm forward
   $J=G91 X30 F1500      30 mm right
   $J=G91 X-30 F1500     30 mm left
   $J=G91 Z1 F6          pump one turn
   ?                     where it is: MPos:X,Y,Z
   !                     pause (~ resumes)
   ```

`error:15` means the move would leave the travel, X 0–175 and Y 0–288 mm from that corner: from the corner,
move `+` first. An `ALARM` needs `$X` (or `$H`) again. Close the Serial Monitor before running the app.

## What GRBL does, and what the laptop does

The laptop plans every pancake, runs the camera and does all the learning. GRBL owns the machine's own safety,
so it still works if the laptop crashes, the cable comes out or a bad line is sent:

* **Homing** (`$H`): X and both Y motors go to the front-left switches. After power-up GRBL won't move until it
  has homed. The app homes it before its first move, and again after any alarm or Stop. It never unlocks it
  with `$X`.
* **Soft limits:** GRBL refuses any X or Y move outside the travel in `machine.json`. This is a second check
  behind the app's own. The pump's limit (`$132`) is 100 L of batter away. After a limit alarm GRBL ignores
  everything until it is reset, so the app resets it before it homes again.
* **Buttons** (if fitted, section 2): *Stop* pauses and *Start* resumes; the app waits for as long as it is
  paused. *E-stop* resets GRBL. If that happens mid-move, the app ends the job with a message and homes again
  next time.
* **No valve** on the batter carriage, so the pump reverses to stop drips. A pinch valve could go on `CoolEn`:
  set `gcode.valve_open` to `M8` and `gcode.valve_close` to `M9`.
