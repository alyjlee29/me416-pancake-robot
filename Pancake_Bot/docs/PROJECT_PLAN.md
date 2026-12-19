# Pancake Bot: approach, interface contract and 4-week plan

*ME416, as of 13 Nov 2026. Software: iterative learning, vision, simulation, HIL, HMI, LLM.
Mechanical: frame, gantry, extruder, griddle.*

---

## 1. Approach (for the professor's sign-off)

**What "decorate" means for us: pancake art drawn in batter.** The machine extrudes batter through a
3–4 mm nozzle onto a hot griddle. It works the way pancake artists do: dark detail lines first
(they cook longest and brown darkest), then medium fills, then the light base pancake over the top.
A person flips it, and the art appears on the underside. The art is drawn **mirrored** so it reads
correctly after the flip.

Why batter rather than icing, syrup or toppings:
* The survey's most common answer to "what kind of decoration do you think of?" was **the shape of the
  pancake itself** (10/18). Batter drawing does both: decorated pancakes *and* shaped pancakes (heart, star…).
* One material, one extruder, no second food system to clean. Food-contact parts are the bottle, the pump tubing and the nozzle.
* Contrast comes from cook time rather than food colouring, so no extra ingredients are needed. Colours could be added later.

**Iterative learning.** Each pancake is a trial. The camera measures every stroke, and the machine
corrects its batter flow and registration for the next pancake. It learns **per class of art**,
so it improves at *letters* in general, not just at one word.

**LLM.** The customer types or says what they want ("birthday cake for Bob"). Claude turns it into a
structured design (text lines, icons from our library, pancake size and shape). A strict JSON schema
means the LLM can only ask for things the machine can actually draw.

## 2. Survey → decisions (18 responses, 11–13 Nov)

| Survey finding | Decision |
|---|---|
| Most want "add a logo or custom image" (**16/18**) | **Logo/image** is the first-priority art class: upload → trace outlines, centerlines for thin parts, and fills |
| "Make letters or numbers" (8/18) | **Text** class with a single-stroke font designed for a 3.5 mm bead (auto-fit to pancake size) |
| "Control pancake size" (8/18) | Size slider of 80–160 mm on every design. Pancake shape is selectable too (circle / heart / star / …) |
| "Draw simple shapes" (7/18) | **Shapes** class: 17 presets + freehand drawing |
| "Upload or create designs in an app" (**12/18**) vs. "tell the machine" (2/18) | The **web app is the primary interface**. The LLM is the "Describe it" box inside the app (and is required by the brief) |
| Use: home (13), food truck (11), events (11) | Cheap hardware (webcam + Arduino), fast setup. A ~4-minute pancake is acceptable for an event queue |
| Price: $100–200 (13/18) | Software must not need expensive sensors. One USB webcam + printed markers handles all sensing |

## 3. Results so far (simulation)

All numbers come from `scripts/experiment.py`. Each class trains on varied designs, then is
tested on **held-out designs it never saw** with learning switched off. Score is 0–100: 50% shape
match (F1), 30% line-width accuracy, 20% fill coverage. The plant parameters are hidden from the
learner; it only sees camera images.

| Dispenser | Class | Held-out score before -> after | Line-width error before -> after | Shape F1 before -> after |
|---|---|---|---|---|
| Batter carriage (pump on the carriage) | text | 87.9 -> **87.9** | 23% -> 23% | 0.99 -> 0.99 |
| Batter carriage (pump on the carriage) | shape | 89.1 -> **90.3** | 21% -> 19% | 0.99 -> 1.00 |
| Batter carriage (pump on the carriage) | logo | 90.2 -> **86.1** | 19% -> 26% | 0.99 -> 0.99 |
| Batter carriage (pump on the carriage) | repeat logo | 87.1 -> **93.1** (same design 8x) | | |

*Setup (re-run 6 Dec on the CAD prototype with the batter carriage): 10" pan, 175 × 290 mm travel, nozzle fixed 60 mm above the pan floor, camera calibrated with batter dots, pump suck-back on. Repeating one logo still climbs from 87 to 93. Class learning now gains little, and logos get worse (90.2 → 86.1), because the carriage's pump makes slow pulses: ~2.5 mL per roller pass, about one pulse every 24 s of line drawing, and the class model learns their timing from the training designs, which doesn't carry over. With the old 0.5 mL pulses on the same geometry logos improve (88.2 → 91.4), and with no pulses 90.8 → 95.0. The pulse size comes from the tube's size (an estimate), so measure mL per turn and re-run `scripts/experiment.py`. If the pulses are real, more rollers, a smaller bore or a dampener after the pump will help more than software. For a report figure that shows learning on its own, run it with `extruder.pressure_relief = false`.*

![learning curves](../results/learning_curves.png)

**Dispenser: the batter carriage (ME team's assembly, 3 Dec; [`x_carriage/README.md`](x_carriage/README.md)).**
It replaces the Rev G5 review design ([`X_carriage_RevG5_review.pdf`](x_carriage/X_carriage_RevG5_review.pdf), 30 Nov) and the earlier
pump + hose and syringe concepts. The carriage rides the X beam on four Ø24 V-wheels. A hanger under it carries a
peristaltic pump on its NEMA 17 (GT2 rotor, two 608 rollers, Ø9.5 tube) and, behind the beam, a 60 × 50 × 125 mm
bottle (≤ 145 mL) that feeds it by gravity. The pump pushes batter straight down into a Ø6.35 steel-tube nozzle,
7 mm left of and 36.3 mm in front of the carriage centre. There is **no Z axis and no valve**. The tip is fixed 247 mm
under the beam's centre (207 mm under the rail tops), and the customer sets the robot's height by hand so it hovers
about 5–7 cm above the pan (ME team, 1 Dec). Software uses 60 mm. Moving mass ~1.0–1.2 kg with a full bottle.

What the simulator assumes until the pump is measured:

| Parameter | Simulated | Why |
|---|---|---|
| Lag (compliance) | 0.3 s | short outlet; only the pump tubing stretches |
| Dead time | 0.13 s | 0.11 s for batter to fall 60 mm, plus the pump |
| Slip | 10% | peristaltic pump with thick batter |
| Roller pulses | ±20% of flow, one per roller pass (~2.5 mL) | two 608 rollers on a 19.5 mm orbit in a Ø64 track, 3/8 × 1/4 in tube: 5.42 mL per turn in theory (final CAD, 10 Dec), ~85% of that in practice |

What it means for software:
* No Z moves. At 60 mm the nozzle passes 20 mm over the 40 mm pan wall, so homing and parking outside the pan still
  work. The G-code writer refuses to park if a fixed nozzle is set lower than the wall + 5 mm.
* No valve, so the pump's suck-back at the end of every stroke (software default) is what stops drips. The pump must reverse.
* The roller pulses follow the rotor, not the drawing, so the learning can't remove them. If real line width wobbles,
  more rollers or a small dampener after the pump will help more than software.

Pan height is no longer open: with the CAD's legs (rail tops 244–364 mm) the tip is 37–157 mm above the table, so a pan
on the table needs the rail tops at ~270 mm, and a hob up to ~95 mm tall also fits. Open items for the ME team: mL per
pump turn and the tube's bore; the bottle's capacity (the README says ≤ 145 mL, its outside is ~315 cm³); and the X belt,
which the carriage clamps 16 mm above the beam's top, ~9 mm under where the CAD's X pulleys run it.

## 4. Interface contract (CAD prototype of 30 Nov: Cartesian gantry with a Y motor on each side, telescoping legs, 10" pan; Arduino + laptop + webcam since 3 Dec)

Travel, park, pan and frame values come from the CAD prototype (the app's *Design* page).
The dispenser is the batter carriage (its own model, `x_carriage.glb`, from the ME team's assembly). The camera mast, limit switches and electronics aren't in the CAD yet.
Electronics (3 Dec; a Mega since 10 Dec): a laptop runs the app and drives an Arduino Mega over USB; a USB webcam on the laptop watches the pan. No Raspberry Pi, ESP32 or Wi-Fi.

Software adapts to whatever is built. These values go in `config/machine.json`.

| Item | What software needs | Default in config |
|---|---|---|
| Controller | **Arduino Mega + CNC Shield V3 running grbl-Mega-5X** (A4988 drivers; a TMC2209 on Y), on a USB cable to the laptop (the MKS Gen L failed on 9 Dec; a Mega replaced the Uno on 10 Dec). Flash GRBL once with the shield's pin map and five `config.h` edits (shield pins, three axes, X/Y-only homing, origin at the switches, normally-closed switches; `firmware/grbl/README.md`). Its settings, `firmware/grbl/settings.txt`, are generated from `machine.json` and written over USB by `scripts/grbl_settings.py --apply`. GRBL owns homing, soft limits and the Stop / Start / E-stop buttons (`firmware/grbl/README.md`, section 2) | `gcode.dialect = grbl`, `gcode.port` |
| Axes | X (motor on the left Y carriage, X slot), Y (one motor per side, on the Y and A slots: the A slot is jumpered as a clone of Y; two NC home switches: X, and one Y switch), **Z = batter pump** (Z slot). **No nozzle lift**: the batter carriage's nozzle is fixed, so the pump takes Z (the robot's GRBL has only X, Y, Z). Homing: X and both Y motors to the **front-left** stops. **Never the pump** | `gcode.extruder_axis = Z`, `z.enabled = false` |
| Pump volume | Run the pump axis (Z) N units into a measuring cup: mm³ per unit (default 5420: one rotor turn, 5.42 mL in theory from the final CAD). Motor steps per unit go to GRBL (`$102`) | `extruder.mm3_per_unit`, `gcode.pump_steps_per_unit` |
| Pump direction | Must reverse (suck-back): the carriage has no nozzle valve | `extruder.pressure_relief` |
| Nozzle height | Fixed: the tip is 207 mm under the rail tops. The customer sets the robot's height so it hovers ~60 mm (5–7 cm) above the pan floor, which clears the 40 mm pan wall for homing and park: rail tops ~270 mm above a pan on the table, within the legs' 244–364 mm | `z.enabled = false`, `z.draw_mm = 60` |
| Workspace | The clear travel, **175 × 288 mm**, measured end to end after homing (10 Dec; the CAD gives 175 × 290: X −85…+90, Y −145…+145 mm from the middle), counted from the front-left stops. X ends where the carriage's V-wheels reach the Y carriages (`scripts/carriage_model.py --travel`). Pan centre (85, 145) = the nozzle with both axes in the middle | `workspace_mm`, `pancake_center_mm` |
| Pan | The CAD's 10" pan: rim 254 mm, wall 40 mm, floor Ø248 mm (the CAD pan has straight walls; **measure the flat floor** of the real pan). Pancakes are limited to floor − 2 × 10 mm and to 160 mm, because there are only 85 mm of X travel left of the pan centre | `pan.*`, `max_diameter_mm` |
| Park position | The home corner, front-left (0, 0), opposite the camera on the Y motors' side, so the X beam and carriage are out of its view. The robot homes and parks before the first photo of the pan | `park_mm` |
| Camera | **USB webcam** (720p or better) plugged into the laptop, on a mast at the rear rail, with an arm reaching over the pan, ~470 mm above the pan floor (~200 mm above the rail tops with the nozzle at 60 mm, ~130 mm over the carriage, which passes under it), seeing the whole pan at **≥2 px/mm**. Its cable must reach the laptop (a USB extension is fine). The laptop's own camera is usually index 0, so the webcam is often 1: `scripts/camera_check.py --list`. **No markers needed** | `camera.index`, `camera.calibration = dots` |
| Camera calibration | Once after mounting the camera or changing the leg height: **Calibrate camera** in the app. The machine pipes 9 batter dots; wipe them off | n/a |
| Pan position | Detected by the camera before every pancake. The design is re-centred in the pan, and the app warns if the pancake won't fit | `pan.detect` |
| Valve (optional) | The carriage has none. A pinch valve on GRBL's coolant output (`M8` / `M9`; the shield's CoolEn, A3) would stop drips without the suck-back | `gcode.valve_open/close` |
| Speeds | 20 mm/s drawing, 30 mm/s fills, 100 mm/s travel, 800 mm/s² accel | `*_speed_mm_s`, `accel_mm_s2` |

**Bring-up order (no batter until step 4):**
1. Motors move: flash grbl-Mega-5X on the Arduino Mega with the shield edits, wire the CNC shield and write the settings (`firmware/grbl/README.md`; until the limit switches are wired, set `gcode.home_cmd` to `""` first, so that neither GRBL, the app nor exported G-code tries to home). Plug in the USB cable, run the first motion test (section 4 there), then `scripts/export_gcode.py --square 100 --dry` through a G-code sender. Measure the square to check steps/mm (GT2 belt on 20-tooth pulleys: 40 mm per motor turn), that both Y motors turn the same way (the gantry stays square) and that no axis is mirrored (fix it with `gcode.dir_invert_mask`).
2. HIL: in the app, pick *Hardware-in-the-loop* and the Arduino's port (filled in when one Arduino is plugged in). The real gantry draws virtual pancakes, which checks the USB link, homing and the vision loop.
3. Camera: mount the webcam on the mast, find its index with `scripts/camera_check.py --list` and set `camera.index`, run `scripts/camera_check.py` for resolution, then **Calibrate camera** (needs batter).
4. Batter: `scripts/sysid.py --port /dev/cu.usbmodem1101 --caliper --save` (the Arduino's port) measures the pump's lag, the line width it reaches (the learner's starting point) and, with calipers on the cooked lines, how much wider the camera reads them. Run the pump axis (Z) 10 units into a measuring cup for `extruder.mm3_per_unit`. Then make real pancakes, starting from the simulation-learned parameters (copy `data/learned/params_sim.json` → `params_hardware.json`).

## 5. Four-week plan (16 Nov → ~11 Dec)

| Week | Software (me) | ME team | Joint milestone |
|---|---|---|---|
| **1** (16–20 Nov) | Send this approach to the professor (Mon). HIL with the real controller as soon as motors move. Camera + marker mount design. Write the LLM evaluation prompts (20 real requests from the survey) | Frame + XY gantry, controller flashed, homing (XY only!). Pick the dispenser | **Dry-run square + letters drawn in air**; HIL pancake with the real controller |
| **2** (23–27 Nov, Thanksgiving) | Real-griddle segmentation tuning (glare, steam), width measurement checked against calipers, camera_check passing | Extruder working, nozzle + retraction, batter recipe (viscosity → bead height) | **First real batter lines**, sysid τ measured |
| **3** (30 Nov–4 Dec) | Train on hardware: ~8 pancakes per class (≈1.2 L batter), seeded from simulation. HMI usability test with 3–5 survey respondents | Reliability: clogging, drips, cleaning, food safety | **Learning curves on real pancakes** for text / shapes / logos |
| **4** (7–11 Dec) | Feature freeze. Final training runs, report figures, demo script, video | Cosmetics, safety guards | **Demo**: customer types a request → pancake improves over runs |

## 6. Risks

| Risk | Mitigation already in software |
|---|---|
| Batter changes batch to batch (viscosity → width) | The flow bias re-learns within 1–2 pancakes. Rerun `sysid.py` for a new recipe |
| Drips / stringing at stroke ends | Pump suck-back of the stored volume (default) + learned end-of-stroke flow. The carriage has no valve, so the pump must reverse |
| Roller pulses make the line wobble | Not learnable (they follow the pump, not the art). Hardware: more rollers or a small dampener after the pump |
| Glare / steam fools the camera | Background subtraction against the empty hot griddle each pancake. Diffuse lighting. Camera off the steam axis |
| Camera gets bumped / legs re-set to another height | Press *Calibrate camera* (9 dots, ~1 min). Small drift is absorbed by the learned registration offset |
| Pan not centred (no base) | Pan found by the camera before every pancake; the design is re-centred and checked to fit |
| USB cable pulled or laptop asleep mid-pancake | GRBL stops after the few moves already in its buffer, and the app ends the job with an error. Keep the laptop plugged in with sleep off during a demo |
| Hardware late | Simulation + HIL mean software, learning and demos don't wait for batter |
| LLM down / no network at the demo | Offline parser handles common requests (birthday, love, holidays, quoted text, shapes, sizes) |
| Thermal / food safety | Markers and electronics outside the griddle. Removable food-contact parts |

## 7. Decisions needed

1. **Professor:** approve "decorate = batter pancake art, with the shape of the pancake as part of it".
2. **Nozzle team:** confirm the pump can reverse (the carriage has no valve), measure mL per turn and the bottle's capacity, and line up the X belt with the carriage's clamp (Section 3). Flash **grbl-Mega-5X** with the shield edits on the Arduino Mega (`firmware/grbl/README.md`).
3. **Team:** which USB webcam (720p or better, on the mast with a cable long enough to reach the laptop), and one Y switch (gantry squared by hand) or two (GRBL squares it on every homing).
4. **Team:** an Anthropic API key for the Claude intent feature in the demo (otherwise the offline parser is used).
