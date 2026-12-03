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
| "Control pancake size" (8/18) | Size slider of 80–200 mm on every design. Pancake shape is selectable too (circle / heart / star / …) |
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
| Rev G5 (pump on the carriage) | text | 87.8 -> **88.7** | 23% -> 21% | 0.99 -> 0.99 |
| Rev G5 (pump on the carriage) | shape | 89.5 -> **90.2** | 20% -> 19% | 1.00 -> 1.00 |
| Rev G5 (pump on the carriage) | logo | 87.6 -> **92.1** | 24% -> 15% | 0.99 -> 1.00 |
| Rev G5 (pump on the carriage) | repeat logo | 89.6 -> **93.1** (same design 8x) | | |

*Setup (re-run 1 Dec on the CAD prototype's geometry with the Rev G5 dispenser): 10" pan, 225 × 290 mm travel, nozzle fixed 60 mm above the pan floor, camera calibrated with batter dots, pump suck-back on. Logos gain the most (87.6 → 92.1), and repeating one logo reaches 93.1. Text and shapes start near 88–90 and gain about 1 point: line-width error stays near 20%, partly because the roller pulses follow the pump, not the drawing, so the class model can't learn them away. The pump's numbers are estimates (see below), so re-run `scripts/experiment.py` once they are measured. For a report figure that shows learning on its own, run it with `extruder.pressure_relief = false`.*

![learning curves](../results/learning_curves.png)

**Dispenser: the Rev G5 X carriage (30 Nov; [`X_carriage_RevG5_review.pdf`](../../X_carriage_RevG5_review.pdf)).**
It replaces the earlier pump + hose and syringe concepts. A peristaltic pump (Rev J) is bolted to its motor in the
cradle under the X beam. A Ø60 mm bottle on the carriage's deck feeds it by gravity through a ~225 mm inlet, and a
short outlet goes to a Luer nozzle clamped in the nozzle holder. There is **no Z axis and no valve**. The tip is fixed
139 mm under the beam, and the customer sets the robot's height by hand so it hovers about 5–7 cm above the pan
(ME team, 1 Dec). Software uses 60 mm.

What the simulator assumes until the pump is measured:

| Parameter | Simulated | Why |
|---|---|---|
| Lag (compliance) | 0.3 s | short outlet; only the pump tubing stretches |
| Dead time | 0.13 s | 0.11 s for batter to fall 60 mm, plus the pump |
| Slip | 10% | peristaltic pump with thick batter |
| Roller pulses | ±20% of flow, one per roller pass (~0.5 mL) | two rollers on sheet 1, assuming ~1 mL per turn |

What it means for software:
* No Z moves. At 60 mm the nozzle passes 20 mm over the 40 mm pan wall, so homing and parking outside the pan still
  work. The G-code writer refuses to park if a fixed nozzle is set lower than the wall + 5 mm.
* No valve, so the pump's suck-back at the end of every stroke (software default) is what stops drips. The pump must reverse.
* The roller pulses follow the rotor, not the drawing, so the learning can't remove them. If real line width wobbles,
  more rollers or a small dampener after the pump will help more than software.

Open items for the ME team: how high the pan sits (with the CAD's legs the tip is 193 mm above the table and 133 mm at
the lowest setting, so the pan needs ~130 mm, or ~70 mm, under it, or shorter posts), mL per pump turn, roller count,
tubing and nozzle sizes, and whether the cradle shortens the X travel (sheet 3).

## 4. Interface contract (CAD prototype of 30 Nov: Cartesian gantry with a Y motor on each side, telescoping legs, 10" pan; Arduino + laptop + webcam since 3 Dec)

Travel, park, pan and frame values come from the CAD prototype (the app's *Mechanical motion* tab).
The dispenser is the Rev G5 X carriage (from its review sheets; not in the CAD file yet). The camera mast, limit switches and electronics aren't in the CAD yet.
Electronics (3 Dec): a laptop runs the app and drives an Arduino Uno over USB; a USB webcam on the laptop watches the pan. No Raspberry Pi, ESP32 or Wi-Fi.

Software adapts to whatever is built. These values go in `config/machine.json`.

| Item | What software needs | Default in config |
|---|---|---|
| Controller | **Arduino Uno + CNC Shield V3 running GRBL 1.1h**, on a USB cable to the laptop. Flash GRBL once with two `config.h` edits (X/Y-only homing, origin at the switches; `firmware/grbl/README.md`). Its settings, `firmware/grbl/settings.txt`, are generated from `machine.json` and written over USB by `scripts/grbl_settings.py --apply`. GRBL owns homing, soft limits and the Stop / Start / E-stop buttons (shield pins Hold / Resume / Abort) | `gcode.dialect = grbl`, `gcode.port` |
| Axes | X (motor on the left Y carriage), Y (one motor per side: the shield's A driver clones Y; one Y switch and the gantry squared by hand, or GRBL's dual-axis option with a second switch to square it on every homing), **Z = batter pump**. **No nozzle lift**: Rev G5 fixes the nozzle to the X carriage, so the pump takes Z (GRBL on the Uno has only X, Y, Z). Homing: X and Y to the **front-left** stops. **Never the pump** | `gcode.extruder_axis = Z`, `z.enabled = false` |
| Pump volume | Run the pump axis (Z) N units into a measuring cup: mm³ per unit. Motor steps per unit go to GRBL (`$102`) | `extruder.mm3_per_unit`, `gcode.pump_steps_per_unit` |
| Pump direction | Must reverse (suck-back): Rev G5 has no nozzle valve | `extruder.pressure_relief` |
| Nozzle height | Fixed: the tip is 139 mm under the X beam. The customer sets the robot's height so it hovers ~60 mm (5–7 cm) above the pan floor, which clears the 40 mm pan wall for homing and park. With the CAD's frame the tip is 193 mm above the table (133 mm at the lowest legs), so the pan must sit ~130 mm (~70 mm) higher, or the posts get shorter: **open** | `z.enabled = false`, `z.draw_mm = 60` |
| Workspace | The prototype's clear travel, **225 × 290 mm** (X −105…+120, Y −145…+145 mm from the frame middle), counted from the front-left stops. Pan centre (105, 145) = frame middle, where the CAD's pan sits | `workspace_mm`, `pancake_center_mm` |
| Pan | The CAD's 10" pan: rim 254 mm, wall 40 mm, floor Ø248 mm (the CAD pan has straight walls; **measure the flat floor** of the real pan). Pancakes are limited to floor − 2 × 10 mm and to 200 mm, because there are only 105 mm of X travel left of the pan centre | `pan.*`, `max_diameter_mm` |
| Park position | The rear-left stops (0, 290), so the X beam and carriage are out of the camera's view of the pan | `park_mm` |
| Camera | **USB webcam** (720p or better) plugged into the laptop, on a mast at the rear rail, with an arm reaching over the pan, ~470 mm above the pan floor (~300 mm above the rail tops with Rev G5 at 60 mm, ~90 mm over its bottle, which passes under it), seeing the whole pan at **≥2 px/mm**. Its cable must reach the laptop (a USB extension is fine). The laptop's own camera is usually index 0, so the webcam is often 1: `scripts/camera_check.py --list`. **No markers needed** | `camera.index`, `camera.calibration = dots` |
| Camera calibration | Once after mounting the camera or changing the leg height: **Calibrate camera** in the app. The machine pipes 9 batter dots; wipe them off | n/a |
| Pan position | Detected by the camera before every pancake. The design is re-centred in the pan, and the app warns if the pancake won't fit | `pan.detect` |
| Valve (optional) | Rev G5 has none. A pinch valve on GRBL's coolant pin (A3; `M8` / `M9`) would stop drips without the suck-back | `gcode.valve_open/close` |
| Speeds | 20 mm/s drawing, 30 mm/s fills, 100 mm/s travel, 800 mm/s² accel | `*_speed_mm_s`, `accel_mm_s2` |

**Bring-up order (no batter until step 4):**
1. Motors move: flash GRBL 1.1h on the Arduino with the two `config.h` edits, wire the CNC shield and write the settings (`firmware/grbl/README.md`; until the limit switches are wired, set `gcode.home_cmd` to `""` first, so that neither GRBL, the app nor exported G-code tries to home). Plug in the USB cable and run `scripts/export_gcode.py --square 100 --dry` through a G-code sender. Measure the square to check steps/mm (GT2 belt on 20-tooth pulleys: 40 mm per motor turn), that both Y motors turn the same way (the gantry stays square) and that no axis is mirrored (fix it with `gcode.dir_invert_mask`).
2. HIL: in the app, pick *Hardware-in-the-loop* and the Arduino's port (filled in when one Arduino is plugged in). The real gantry draws virtual pancakes, which checks the USB link, homing and the vision loop.
3. Camera: mount the webcam on the mast, find its index with `scripts/camera_check.py --list` and set `camera.index`, run `scripts/camera_check.py` for resolution, then **Calibrate camera** (needs batter).
4. Batter: `scripts/sysid.py --port /dev/cu.usbmodem1101 --save` (the Arduino's port) measures the pump's lag. Run the pump axis (Z) 10 units into a measuring cup for `extruder.mm3_per_unit`. Then make real pancakes, starting from the simulation-learned parameters (copy `data/learned/params_sim.json` → `params_hardware.json`).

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
| Drips / stringing at stroke ends | Pump suck-back of the stored volume (default) + learned end-of-stroke flow. Rev G5 has no valve, so the pump must reverse |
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
2. **Nozzle team:** confirm the Rev J pump can reverse (Rev G5 has no valve), measure mL per turn, and decide how high the pan sits under the fixed nozzle (Section 3). Flash **GRBL 1.1h** with the two `config.h` edits on the Arduino (`firmware/grbl/README.md`).
3. **Team:** which USB webcam (720p or better, on the mast with a cable long enough to reach the laptop), and one Y switch (gantry squared by hand) or two (GRBL squares it on every homing).
4. **Team:** an Anthropic API key for the Claude intent feature in the demo (otherwise the offline parser is used).
