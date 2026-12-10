# Pancake Bot — software stack

ME416 robotic pancake decorator. The machine draws pancake art in batter
(dark details first, then fills, then the base, then a human flips it). It understands requests in
plain English ("I want a birthday cake for Bob" → *HAPPY / BIRTHDAY / BOB* + a cake), and it **gets
better with every pancake**. An overhead camera measures each stroke, and iterative learning control
corrects batter flow and registration for each class of art.

Everything runs today **without the machine**: a physics simulator and a hardware-in-the-loop mode
let us build, train and demo while the ME team builds the hardware. When the machine is ready, it is
the same code with a different backend.

**Hardware:** a laptop runs this app. It sends G-code over a USB cable to an **Arduino Mega with a CNC Shield V3
running grbl-Mega-5X** (X, both Y motors, and the batter pump on Z), and a **USB webcam** on the laptop looks down at the pan.
There is no Raspberry Pi, ESP32 or Wi-Fi link in the robot.

```
 customer ──► HMI (web app) ──► LLM intent ──► DesignSpec ──► compose ──► planner ──► G-code
                 ▲                (Claude)       (JSON)      (text/shapes/   (mirror,      │
                 │                                            logo/draw)     order, ILC    ▼
                 │                                                           flow model)  Machine
   learning ◄── metrics ◄── segmentation ◄── rectify (ArUco) ◄── camera ◄────────────── ├─ SimMachine   (all simulated)
   curves        (width, offset, F1, fill)                                              ├─ HILMachine   (real Arduino + simulated batter/camera)
                                                                                        └─ SerialMachine(real robot: Arduino over USB + webcam)
```

## Quick start (view the simulation)

No hardware needed. Use Python 3.13. From the repo root:

```bash
# macOS / Linux
cd Pancake_Bot
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
.venv/bin/python -m pancakebot.hmi            # then open http://127.0.0.1:8000
```

```powershell
# Windows (PowerShell)
cd Pancake_Bot
py -3.13 -m venv .venv; .venv\Scripts\pip install -r requirements.txt
.venv\Scripts\python -m pancakebot.hmi        # then open http://127.0.0.1:8000
```

The app starts on the **Simulation** backend. Open **Sim**, describe or build a design, press **Make it!**, and watch
the robot pour it and the *Camera check* compare it with the design. The first run calibrates the simulated camera by itself. **Train** runs
several pancakes in a row and fills in the learning curves. Learned parameters and calibrations are saved
under `data/` and are not committed, so everyone starts from a fresh machine.

The site has four pages (`#home`, `#about`, `#sim`, `#design` in the URL open one directly; the old
`#learning`, `#combined` and `#mechanics` links still work):

1. **Home**: the title, links to the other pages and the team. Team names are the `<ul id="team">` list in
   `pancakebot/hmi/static/index.html`.
2. **About**: what the robot does and how to use the simulation.
3. **Sim**: the only page that commands the robot. Design a pancake, watch the CAD gantry pour it with the batter
   carriage (same G-code as the real machine), then the camera check, the learning curves, **Train**, and the Results
   tiles: accuracy (mean line error, and how much of the line was found) and precision (its spread) over the last 5 pancakes. While a job runs, the other
   pages lock and a **STOP** button sits under the banner.
4. **Design**: the whole robot in 3D, labelled, with sliders for both axes and part groups you can hide.

The 3D views need no internet: three.js (r160, MIT) is in `pancakebot/hmi/static/vendor/three/`, and the CAD models are
`pancakebot/hmi/static/models/prototype_nov30.glb` (frame and gantry) and `x_carriage.glb` (batter carriage). To show a
newer gantry, replace the first with a new export from `xy-gantry/.../export.py`; keep the part names (`x_carriage`,
`y_carriage_left`, ...), because the app moves parts by name. For a new carriage, run `scripts/carriage_model.py` on
the ME team's assembly STLs; `--travel` re-checks the clear travel. Only the Home page's fonts come from the internet; offline, the title stays in a system font.

**Dispenser: the batter carriage** (ME team's assembly, 3 Dec 2026: [`docs/x_carriage/README.md`](docs/x_carriage/README.md)).
The carriage rides the X beam on four V-wheels, and a hanger under it carries a peristaltic pump on its NEMA 17 (GT2
rotor, two 608 rollers) and a 60 × 50 × 125 mm bottle (≤ 145 mL) behind the beam that feeds the pump by gravity. The
pump pushes batter straight down into the nozzle, a Ø6.35 steel tube. There is **no Z axis and no valve**: the tip is
fixed 207 mm under the rail tops, and the customer sets the robot's height by hand so it hovers about 5–7 cm above the
pan (`z.draw_mm = 60`). That clears the 40 mm pan wall, so homing and parking outside the pan still work. The
carriage's wheels limit X to 175 mm of travel, so pancakes are at most 160 mm. The pump's numbers in the simulator
(lag, slip, ~5 mL per turn from the tube's size, two roller pulses per turn) are estimates until `scripts/sysid.py`
and a measuring cup replace them.

* **LLM:** the offline rule-based parser is the default, and it's what customers and teammates use (no key, no
  internet). For the class demo, an engineer can set `ANTHROPIC_API_KEY` in their shell to use Claude
  (`claude-opus-5-5`, structured JSON output); any failure falls back to the offline parser. Without a key, the
  Claude library isn't even loaded. Never commit the key.
* **Demo link:** `http://127.0.0.1:8000/?prompt=I%20want%20a%20birthday%20cake%20for%20Bob` fills in the prompt and interprets it.
* `python -m pancakebot.hmi --host 0.0.0.0` lets phones and teammates on the same Wi-Fi open
  `http://<this laptop's IP>:8000`. See [Security](#security) first.

## What's where

| Path | What it does |
|---|---|
| `pancakebot/design/` | `spec.py` (the contract the LLM/app fill in), `font.py` (single-stroke font sized for a 3.5 mm bead), `shapes.py` (17 presets), `compose.py` (layout, logo tracing, fills, pancake shape/size), `raster.py` |
| `pancakebot/llm/intent.py` | Natural language → `DesignSpec` with Claude (strict JSON schema), plus an offline fallback |
| `pancakebot/planner.py`, `gcode.py` | Mirror for the flip, stroke ordering, resampling, learned flow + registration, G-code for **Marlin** (E axis) or **GRBL** (extruder on Z/A) |
| `pancakebot/sim/` | G-code motion planner, batter-carriage dispenser dynamics (lag, dead time including the fall from the nozzle, slip, ooze, a pulse per roller pass), batter spreading + browning, synthetic camera with ArUco markers |
| `pancakebot/vision/` | `autocal.py`: marker-free camera calibration (piped batter dots) + pan detection. Also: optional ArUco calibration, batter segmentation (background subtraction), per-stroke width/offset measurement, IoU/F1/fill metrics |
| `pancakebot/learning/` | Class-level basis-function ILC, pointwise (repeat) ILC, registration ILC, training curricula, extruder system ID |
| `pancakebot/machine/` | `SimMachine`, `SerialMachine` (G-code to the Arduino over **USB** + the USB webcam), `HILMachine`, `FakeGrbl` (emulates grbl-Mega-5X on the Mega, on a pty or TCP), `grbl.py` (the Arduino's GRBL settings, from `machine.json`) |
| `firmware/grbl/` | [`README.md`](firmware/grbl/README.md): flashing grbl-Mega-5X on the Mega with the shield's pin map (`cpu_map_cnc_shield.h`) and the `config.h` edits it needs, wiring the CNC Shield V3, first motion test. `settings.txt`: the GRBL settings, **generated** from `config/machine.json` by `scripts/grbl_settings.py`, which also writes them to the Arduino: X/Y homing (never the pump), soft limits, top speeds, cornering |
| `pancakebot/runner.py` | One pancake = one learning trial (draw layer → photo → measure → … → learn) |
| `pancakebot/hmi/` | FastAPI server + single-page app with four pages. `motion.py` turns a pancake (or a plan) into the 3D replay: nozzle X/Y/Z, pump vs. nozzle flow, and when batter landed on each spot. `static/app.js` runs the pages and the tab lock, `static/motion.js` the two 3D views (Sim, Design), `static/home.js` the Home animation |
| `scripts/` | `experiment.py` (report figures), `grbl_settings.py`, `fake_arduino.py`, `hil_demo.py`, `sysid.py`, `camera_check.py` (`--list` finds the webcam), `export_gcode.py`, `make_markers.py` (only for the optional marker mode) |
| `config/machine.json` | **Every hardware fact lives here.** The ME team edits this file, not the code. Travel, park and pan come from the CAD prototype (the Design page) |
| `docs/PROJECT_PLAN.md` | Approach memo for the professor, survey → decisions, dispenser findings, ME interface contract, 4-week plan |
| `docs/CUSTOMER_SETUP.md` | Planned customer experience with a laptop, a USB cable and a webcam, step by step |

## Machine backends

| Backend (HMI → Machine) | Motion | Batter + camera | Use it for |
|---|---|---|---|
| Simulation | simulated (from the G-code) | simulated: the CAD's 10" pan, the pump on the batter carriage, camera on a rear mast | developing, training, demos |
| Robot (Arduino over USB, webcam) | real: GRBL on the Arduino, on its USB port (`/dev/cu.usbmodem…`, `COM3`) | real: the USB webcam at `camera.index` | the final product |
| Hardware-in-the-loop | **real Arduino** (or `scripts/fake_arduino.py`) | simulated from GRBL's reported positions | bring-up *before batter is loaded* (USB link, homing, timing) |

The app lists the laptop's serial ports and fills in the Arduino's by itself when exactly one is plugged in.
When it connects it checks that GRBL is the Pancake Bot build and that its settings match `machine.json`.

**No markers needed.** The camera is calibrated once by letting the machine pipe 9 batter dots
(**Calibrate camera** in the app). Before every pancake the camera finds the pan, and the design is
centred in it, because the robot has no base and the pan is never in quite the same spot.

```bash
.venv/bin/python scripts/fake_arduino.py        # pretend Arduino, prints a port like /dev/ttys012 → HMI: Hardware-in-the-loop, that port
.venv/bin/python scripts/fake_arduino.py --tcp 2323   # Windows: port socket://127.0.0.1:2323
.venv/bin/python scripts/hil_demo.py --fake     # same idea from the command line
.venv/bin/python scripts/camera_check.py --list # a photo from each camera: set camera.index to the webcam (a laptop's own camera is usually 0)
```

### What the Arduino does, and what the laptop does

The laptop plans every pancake, runs the webcam and does all the learning. The Arduino runs grbl-Mega-5X with the
settings in `firmware/grbl/settings.txt`, and owns the machine's own safety, so it holds even if the laptop
crashes, the cable comes out or the app sends a bad line:

* **Homing:** X and both Y motors go to the front-left switches; the pump on Z never homes. The fixed nozzle passes about
  20 mm over the pan wall on the way. After power-up GRBL won't move until it has homed. The app homes it
  before its first move (and after any alarm or Stop); it never unlocks it with `$X`.
* **Soft limits:** it refuses any move outside the travel in `machine.json`, as a second check behind the app's own.
  After a limit alarm GRBL ignores everything until it is reset, so the app resets it before homing again.
* **Buttons on the robot** (if fitted, on the Mega's A9-A11): *Stop* (Hold) pauses mid-stroke and *Start* (Resume) resumes; the
  app waits as long as it's paused. *E-stop* (Abort) resets GRBL (also wire it to cut motor power); mid-move,
  the app ends the job with a message and homes again next time.
* **Valve (optional):** the carriage has none, so the pump reverses to stop drips. A pinch valve can go on GRBL's
  coolant pin (`M8` / `M9`).

To set up the Arduino, follow [`firmware/grbl/README.md`](firmware/grbl/README.md): flash grbl-Mega-5X with the shield's
pin map and five edits to its `config.h` (stock GRBL would home Z, which is the pump; the switches are normally closed), wire the
CNC shield (section 2), then write the settings with `python scripts/grbl_settings.py --apply --port <port>`.
Do that again whenever `machine.json` changes; the app warns when the Arduino's settings differ, and a test
fails if `settings.txt` is stale.
For bring-up before the limit switches are fitted, set `gcode.home_cmd` to `""` and write the settings again:
the app then only unlocks GRBL and takes the gantry's current position as the origin.

## How the learning works (short version)

Every pancake is a trial. After each shade layer the head parks, the camera photographs the
griddle, and the vision code measures **bead width and lateral offset every 1 mm along every
stroke**. Three learners update:

1. **Class model (basis-function ILC).** Flow multiplier `m(s) = 1 + φ(s)·θ_class`, with features for
   bias, start transients (fast/slow), end transients (fast/slow), corner slow-down, and dots. The
   update is a regularized least-squares step using a nominal lag model as the learning filter. The
   features come from geometry, so what is learned on some words transfers to **new** words.
   `θ_class = prior + θ_machine + δ_class`: the pump is the same for every class, so most of it is learned
   once, and each class keeps only a small difference. The prior comes from the step test (`scripts/sysid.py`).
2. **Repeat model (pointwise ILC).** `u_{k+1}(s) = Q[u_k(s) − L·e_k(s+δ)]` per stroke, for a design printed over and over
   (a café's logo). It uses a phase lead δ = v·τ and a Gaussian Q-filter.
3. **Registration.** A least-squares XY offset from the lateral errors along the stroke normals.

Two corrections come before the learning. The G-code runs the pump `extruder.dead_s` (batter's fall time)
ahead of the nozzle, so lines start and end at full width. The camera's width over-read
(`camera.width_bias_mm`, from `scripts/sysid.py --caliper`) is subtracted from every width it measures.
`scripts/learning_study.py` compares these against other learning-rate laws in simulation
(`results/learning_study/summary.md`).

Classes come from the customer survey: **logos/images (16/18)**, letters & numbers (8/18), simple shapes (7/18).
Size control (8/18) is a parameter of every class.

## Tests

```bash
.venv/bin/python -m pytest -q        # 118 tests, ~85 s: design, G-code, sim, vision + calibration, learning, LLM (mocked), USB/HIL, Arduino GRBL build/homing/limits/buttons/settings, HMI + 3D replay + security
```

## Security

The app has **no login**: whoever can open the page can drive the robot. Keep it that way only on networks you control.

* By default the server listens on `127.0.0.1` (this laptop only). `--host 0.0.0.0` opens it to the
  whole network; for demos use a phone hotspot or a pocket router that you control, not campus or café Wi-Fi.
* The server only answers to IP addresses, `localhost` and `*.local` names, and refuses POSTs coming from
  other websites. This blocks DNS-rebinding and cross-site attacks from pages you happen to visit. To open it
  through another name (e.g. Tailscale), start it with `--allow-host <name>`.
* Every G-code move is checked against `workspace_mm` before it is sent, and designs from the browser are
  validated (freehand points stay on the pancake; image ids can't name files outside `data/uploads/`). The
  Arduino's GRBL enforces the same travel again with its own soft limits, and its Stop and E-stop buttons work
  without the app. The robot is only reachable through the laptop's USB port: a `socket://` machine address is
  accepted only for the emulator on the laptop itself.
* The repo is public: keep API keys in environment variables, never in `config/machine.json` or the code.
