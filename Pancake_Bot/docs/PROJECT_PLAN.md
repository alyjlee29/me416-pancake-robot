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
* One material, one extruder, no second food system to clean. Food-contact parts are a removable syringe and nozzle.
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

| Nozzle concept | Class | Held-out score before -> after | Line-width error before -> after | Shape F1 before -> after |
|---|---|---|---|---|
| Syringe on carriage | text | 91.6 -> **91.3** | 16% -> 17% | 1.00 -> 1.00 |
| Syringe on carriage | shape | 90.1 -> **91.1** | 19% -> 17% | 1.00 -> 1.00 |
| Syringe on carriage | logo | 90.2 -> **86.3** | 19% -> 27% | 0.99 -> 0.99 |
| Syringe on carriage | repeat logo | 88.7 -> **89.8** (same design 8x) | | |
| **Pump + hose (our design)** | text | 86.3 -> **88.3** | 26% -> 23% | 1.00 -> 1.00 |
| **Pump + hose (our design)** | shape | 87.3 -> **91.7** | 24% -> 16% | 1.00 -> 1.00 |
| **Pump + hose (our design)** | logo | 86.7 -> **94.8** | 25% -> 10% | 0.99 -> 1.00 |
| **Pump + hose (our design)** | repeat logo | 85.2 -> **91.0** (same design 8x) | | |

*Setup (re-run 30 Nov on the CAD prototype's geometry): 10" pan, 225 × 290 mm travel, camera calibrated with batter dots, pump suck-back on. Because calibration and suck-back already remove the biggest errors, the untrained machine starts higher, so learning has less left to fix. The syringe starts near the ~92 ceiling set by camera resolution. Our hose design gains the most, especially on logos (86.7 → 94.8). The syringe logo row drops only because one of its two held-out pancakes hit a measurement glitch: one stroke had just 6 measurable mm, which read 2.6× too wide. Run again, the same design scores 95.5 with the same learned model. For a report figure that shows learning on its own, run `scripts/experiment.py` with `extruder.pressure_relief = false`.*

![learning curves](../results/learning_curves.png)

**Dispenser (updated 19 Nov for the chosen design: hose-fed nozzle on a Z unit).**
Earlier simulation favoured a syringe on the carriage. The team chose hose dispensing, so the
simulator now models that. The hose matters because it **stores pressurized batter** (≈ lag × flow,
~240 mm³ during fills). The stored batter keeps dripping after the pump stops, which leaves strings
across the pan and starved, streaky starts. Simulated, with learning on, 6 pancakes each:

| Hose setup | First pancake | After learning | What it looks like |
|---|---|---|---|
| Pump only, small 25 mm³ retract | 80.9 | 84.8 | strings between letters, blobs at every letter end, gaps in the fill |
| Pump reverses by the stored volume at each stroke end (**software default now**) | 86.7 | 89.4 | no strings; some blobs at letter ends |
| **Pinch / shut-off valve at the nozzle** | 87.4 | 89.2 | clean letters and fill from the first pancake |

Recommendations for the nozzle team:
* **Add a pinch valve at the nozzle** if at all possible. Enable it in the config with `gcode.valve_open = "M62 P0"` / `valve_close = "M63 P0"` (FluidNC digital output).
* Keep the hose **short and stiff**, with as little dead volume as possible. Lag still caps quality: an earlier sweep scored 88.6 / 87.0 / 85.7 for τ = 0.35 / 0.6 / 0.9 s.
* The pump must be able to **reverse** for the suck-back.
* Pump pulsation does not matter. With and without the pulse dampener, scores were identical.

## 4. Interface contract (CAD prototype of 30 Nov: Cartesian gantry with a Y motor on each side, telescoping legs, 10" pan, ESP32)

Travel, park, pan and frame values come from the CAD prototype (the app's *Mechanical motion* tab).
The dispenser, camera mast, limit switches and electronics aren't in the CAD yet.

Software adapts to whatever is built. These values go in `config/machine.json`.

| Item | What software needs | Default in config |
|---|---|---|
| Controller | **ESP32 running FluidNC**: two-motor Y axis built in, Wi-Fi, Telnet port 23. Flash once; Wi-Fi is set by command, no reflash. See `docs/WIRELESS.md`. Its config, `firmware/fluidnc/config.yaml`, is generated from `machine.json` by `scripts/fluidnc_config.py`; fill in the board's pins. The ESP32 owns homing, soft limits and the Stop / Start / E-stop buttons | `gcode.dialect = grbl`, `gcode.host` |
| Axes | X (motor on the left Y carriage), Y (one motor per side, one limit switch each so FluidNC squares the gantry), **Z = nozzle lift** (spool on the X carriage), **A = batter pump**. Homing: Z up first (nozzle out of the pan), then X and Y to the **front-left** stops. **Never the pump** | `gcode.extruder_axis = A`, `z.*` |
| Pump volume | Run the A axis N units into a measuring cup: mm³ per unit | `extruder.mm3_per_unit` |
| Pump direction | Must reverse (suck-back), unless there is a nozzle valve | `extruder.pressure_relief` |
| Nozzle height | Z zero = nozzle touching the pan floor. Dispense at 2 mm, travel at 8 mm, and 50 mm to and from park so the nozzle clears the 40 mm pan wall. In the CAD the rail tops are 301 mm above the pan floor (legs adjust 244–364 mm above the table), so the Z string must reach that far plus the dispenser | `z.draw_mm`, `z.travel_mm`, `z.clear_mm` |
| Workspace | The prototype's clear travel, **225 × 290 mm** (X −105…+120, Y −145…+145 mm from the frame middle), counted from the front-left stops. Pan centre (105, 145) = frame middle, where the CAD's pan sits | `workspace_mm`, `pancake_center_mm` |
| Pan | The CAD's 10" pan: rim 254 mm, wall 40 mm, floor Ø248 mm (the CAD pan has straight walls; **measure the flat floor** of the real pan). Pancakes are limited to floor − 2 × 10 mm and to 200 mm, because there are only 105 mm of X travel left of the pan centre | `pan.*`, `max_diameter_mm` |
| Park position | The rear-left stops (0, 290), so the X beam and carriage are out of the camera's view of the pan | `park_mm` |
| Camera | **Wi-Fi snapshot camera** (ESP32-CAM / XIAO ESP32-S3 Sense) on a mast at the rear rail, with an arm reaching over the pan, ~470 mm above the pan floor (~170 mm above the rail tops, ~35 mm over the X carriage, which passes under it), seeing the whole pan at **≥2 px/mm**. **No markers needed** | `camera.url`, `camera.calibration = dots` |
| Camera calibration | Once after mounting the camera or changing the leg height: **Calibrate camera** in the app. The machine pipes 9 batter dots; wipe them off | n/a |
| Pan position | Detected by the camera before every pancake. The design is re-centred in the pan, and the app warns if the pancake won't fit | `pan.detect` |
| Valve (recommended) | Pinch valve on a FluidNC digital output | `gcode.valve_open/close` |
| Speeds | 20 mm/s drawing, 30 mm/s fills, 100 mm/s travel, 800 mm/s² accel | `*_speed_mm_s`, `accel_mm_s2` |

**Bring-up order (no batter until step 4):**
1. Motors move: flash FluidNC with `firmware/fluidnc/config.yaml` (pins filled in for the board; until the limit switches are wired, set `gcode.home_cmd` to `""` so neither the app nor exported G-code tries to home), connect over Wi-Fi, and run `scripts/export_gcode.py --square 100 --dry`. Measure the square to check steps/mm (GT2 belt on 20-tooth pulleys: 40 mm per motor turn), that both Y motors turn the same way (the gantry stays square) and that no axis is mirrored.
2. HIL: in the app, pick *Hardware-in-the-loop*, address `pancakebot.local`. The real gantry draws virtual pancakes, which checks the Wi-Fi link, homing, Z lifts and the vision loop.
3. Camera: mount it on the mast, set `camera.url`, run `scripts/camera_check.py` for resolution, then **Calibrate camera** (needs batter).
4. Batter: `scripts/sysid.py --port pancakebot.local --save` measures the hose lag. Then make real pancakes, starting from the simulation-learned parameters (copy `data/learned/params_sim.json` → `params_hardware.json`).

## 5. Four-week plan (16 Nov → ~11 Dec)

| Week | Software (me) | ME team | Joint milestone |
|---|---|---|---|
| **1** (16–20 Nov) | Send this approach to the professor (Mon). HIL with the real controller as soon as motors move. Camera + marker mount design. Write the LLM evaluation prompts (20 real requests from the survey) | Frame + XY gantry, controller flashed, homing (XY only!). Pick Method 1/2 | **Dry-run square + letters drawn in air**; HIL pancake with the real controller |
| **2** (23–27 Nov, Thanksgiving) | Real-griddle segmentation tuning (glare, steam), width measurement checked against calipers, camera_check passing | Extruder working, nozzle + retraction, batter recipe (viscosity → bead height) | **First real batter lines**, sysid τ measured |
| **3** (30 Nov–4 Dec) | Train on hardware: ~8 pancakes per class (≈1.2 L batter), seeded from simulation. HMI usability test with 3–5 survey respondents | Reliability: clogging, drips, cleaning, food safety | **Learning curves on real pancakes** for text / shapes / logos |
| **4** (7–11 Dec) | Feature freeze. Final training runs, report figures, demo script, video | Cosmetics, safety guards | **Demo**: customer types a request → pancake improves over runs |

## 6. Risks

| Risk | Mitigation already in software |
|---|---|
| Batter changes batch to batch (viscosity → width) | The flow bias re-learns within 1–2 pancakes. Rerun `sysid.py` for a new recipe |
| Drips / stringing from the hose | Pump suck-back of the stored volume (default) + learned end-of-stroke flow. A nozzle pinch valve fixes it in hardware |
| Glare / steam fools the camera | Background subtraction against the empty hot griddle each pancake. Diffuse lighting. Camera off the steam axis |
| Camera gets bumped / legs re-set to another height | Press *Calibrate camera* (9 dots, ~1 min). Small drift is absorbed by the learned registration offset |
| Pan not centred (no base) | Pan found by the camera before every pancake; the design is re-centred and checked to fit |
| Wi-Fi blocked or isolated on campus | Bring a travel router or use a phone hotspot (`docs/WIRELESS.md`). USB cable still works as a fallback |
| Hardware late | Simulation + HIL mean software, learning and demos don't wait for batter |
| LLM down / no network at the demo | Offline parser handles common requests (birthday, love, holidays, quoted text, shapes, sizes) |
| Thermal / food safety | Markers and electronics outside the griddle. Removable food-contact parts |

## 7. Decisions needed

1. **Professor:** approve "decorate = batter pancake art, with the shape of the pancake as part of it".
2. **Nozzle team:** is there a pinch/shut-off valve at the nozzle, and can the pump reverse? (Section 3.) Flash **FluidNC** on the ESP32.
3. **Team:** which Wi-Fi to use at the demo (travel router or phone hotspot recommended; `docs/WIRELESS.md`) and which camera (ESP32-CAM on a mast recommended).
4. **Team:** an Anthropic API key for the Claude intent feature in the demo (otherwise the offline parser is used).
