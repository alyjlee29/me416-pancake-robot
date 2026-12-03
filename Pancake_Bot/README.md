# Pancake Bot — software stack

ME416 robotic pancake decorator. The machine draws pancake art in batter
(dark details first, then fills, then the base, then a human flips it). It understands requests in
plain English ("I want a birthday cake for Bob" → *HAPPY / BIRTHDAY / BOB* + a cake), and it **gets
better with every pancake**. An overhead camera measures each stroke, and iterative learning control
corrects batter flow and registration for each class of art.

Everything runs today **without the machine**: a physics simulator and a hardware-in-the-loop mode
let us build, train and demo while the ME team builds the hardware. When the machine is ready, it is
the same code with a different backend.

```
 customer ──► HMI (web app) ──► LLM intent ──► DesignSpec ──► compose ──► planner ──► G-code
                 ▲                (Claude)       (JSON)      (text/shapes/   (mirror,      │
                 │                                            logo/draw)     order, ILC    ▼
                 │                                                           flow model)  Machine
   learning ◄── metrics ◄── segmentation ◄── rectify (ArUco) ◄── camera ◄────────────── ├─ SimMachine   (all simulated)
   curves        (width, offset, F1, fill)                                              ├─ HILMachine   (real GRBL + simulated batter/camera)
                                                                                        └─ SerialMachine(real robot)
```

## Quick start (view the simulation)

No hardware needed. Use Python 3.13. From the repo root:

```bash
# macOS / Linuxpls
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

The app starts on the **Simulation** backend. Describe or build a design, press **Make it!**, and watch the
*Camera* / *Target vs actual* tabs. The first run calibrates the simulated camera by itself. **Train** runs
several pancakes in a row and fills in the learning curves. Learned parameters and calibrations are saved
under `data/` and are not committed, so everyone starts from a fresh machine.

The page has three tabs (`#learning`, `#mechanics`, `#combined` in the URL open one directly):

1. **Iterative learning**: design, make and train, as above.
2. **Mechanical motion**: the CAD prototype of the X/Y/Z gantry (state of 30 Nov 2026). Sliders move the
   gantry and the X carriage. You can show or hide part groups, and the open mechanical issues are listed beside the model.
3. **Combined**: the same CAD gantry driven by the last pancake's G-code, through the simulator's motion planner.
   It carries the Rev G5 batter carriage (pump, bottle, fixed nozzle) in place of the CAD's X carriage and Z spool.
   Batter appears in the pan where the simulated dispenser actually put it, and the camera flashes at every layer photo.
   The score and learning curves update as pancakes are made. A strip chart shows pump command against the batter
   that actually leaves the nozzle, which is the lag the learning corrects. *Fits the frame?* checks the G-code
   against the prototype's measured travel. Before anything is made, it shows the planned motion of the tab 1 design.

The 3D tabs need no internet: three.js (r160, MIT) is in `pancakebot/hmi/static/vendor/three/`, and the CAD model is
`pancakebot/hmi/static/models/prototype_nov30.glb`. To show a newer CAD state, replace that file with a new
export from `xy-gantry/.../export.py`. Keep the part names (`x_carriage`, `y_carriage_left`, ...), because the
app moves parts by name.

**Dispenser: the Rev G5 X carriage** ([`X_carriage_RevG5_review.pdf`](../X_carriage_RevG5_review.pdf), 30 Nov 2026).
A peristaltic pump (Rev J) sits on its motor in the cradle under the X beam. It is fed by gravity from a Ø60 mm bottle
on the carriage's deck and pushes batter through a short outlet to a Luer nozzle. There is **no Z axis and no valve**:
the nozzle tip is fixed 139 mm under the beam, and the customer sets the robot's height by hand so it hovers about
5–7 cm above the pan (`z.draw_mm = 60`). That clears the 40 mm pan wall, so homing and parking outside the pan
still work. The pump's numbers in the simulator (lag, slip, ~1 mL per turn, two roller pulses per turn) are estimates
until `scripts/sysid.py` and a measuring cup replace them. Tab 3 draws the carriage from the PDF's sheets, since it
isn't in the CAD file yet.

* **LLM:** the offline rule-based parser is the default, and it's what customers and teammates use (no key, no
  internet). For the class demo, an engineer can set `ANTHROPIC_API_KEY` in their shell to use Claude
  (`claude-opus-5-5`, structured JSON output); any failure falls back to the offline parser. Without a key, the
  Claude library isn't even loaded. Never commit the key.
* **Demo link:** `http://127.0.0.1:8000/?prompt=I%20want%20a%20birthday%20cake%20for%20Bob` fills in the prompt and interprets it.
* `python -m pancakebot.hmi --host 0.0.0.0` lets phones and teammates on the same Wi-Fi open
  `http://<this computer's IP>:8000`. See [Security](#security) first.

## What's where

| Path | What it does |
|---|---|
| `pancakebot/design/` | `spec.py` (the contract the LLM/app fill in), `font.py` (single-stroke font sized for a 3.5 mm bead), `shapes.py` (17 presets), `compose.py` (layout, logo tracing, fills, pancake shape/size), `raster.py` |
| `pancakebot/llm/intent.py` | Natural language → `DesignSpec` with Claude (strict JSON schema), plus an offline fallback |
| `pancakebot/planner.py`, `gcode.py` | Mirror for the flip, stroke ordering, resampling, learned flow + registration, G-code for **Marlin** (E axis) or **GRBL** (extruder on Z/A) |
| `pancakebot/sim/` | G-code motion planner, Rev G5 dispenser dynamics (lag, dead time including the fall from the nozzle, slip, ooze, a pulse per roller pass), batter spreading + browning, synthetic camera with ArUco markers |
| `pancakebot/vision/` | `autocal.py`: marker-free camera calibration (piped batter dots) + pan detection. Also: optional ArUco calibration, batter segmentation (background subtraction), per-stroke width/offset measurement, IoU/F1/fill metrics |
| `pancakebot/learning/` | Class-level basis-function ILC, pointwise (repeat) ILC, registration ILC, training curricula, extruder system ID |
| `pancakebot/machine/` | `SimMachine`, `SerialMachine` (G-code over **Wi-Fi/TCP** or USB + Wi-Fi/USB camera), `HILMachine`, `FakeGrbl` (FluidNC/GRBL emulator on TCP or a pty), `fluidnc.py` (writes the ESP32's FluidNC config) |
| `firmware/fluidnc/config.yaml` | The ESP32's FluidNC config, **generated** from `config/machine.json` by `scripts/fluidnc_config.py`: X/Y homing + Y squaring (no Z), soft limits, top speeds, Stop/Start/E-stop buttons, optional valve output. Pins are `NO_PIN` until the controller board is chosen |
| `pancakebot/runner.py` | One pancake = one learning trial (draw layer → photo → measure → … → learn) |
| `pancakebot/hmi/` | FastAPI server + single-page app with 3 tabs. `motion.py` turns a pancake (or a plan) into the 3D replay: nozzle X/Y/Z, pump vs. nozzle flow, and when batter landed on each spot. `static/motion.js` holds the two 3D tabs |
| `scripts/` | `experiment.py` (report figures), `fake_esp32.py`, `hil_demo.py`, `sysid.py`, `camera_check.py`, `export_gcode.py`, `fluidnc_config.py`, `make_markers.py` (only for the optional marker mode) |
| `config/machine.json` | **Every hardware fact lives here.** The ME team edits this file, not the code. Travel, park and pan come from the CAD prototype (tab 2) |
| `docs/PROJECT_PLAN.md` | Approach memo for the professor, survey → decisions, dispenser findings, ME interface contract, 4-week plan |
| `docs/WIRELESS.md` | Options for getting designs to the ESP32 without a cable (and the camera back) |
| `docs/CUSTOMER_SETUP.md` | Planned customer experience: each robot hosts the app on its own Raspberry Pi; setup from a phone, step by step, and which Pi to use |

## Machine backends

| Backend (HMI → Machine) | Motion | Batter + camera | Use it for |
|---|---|---|---|
| Simulation | simulated (from the G-code) | simulated: the CAD's 10" pan, the Rev G5 pump on the carriage, camera on a rear mast | developing, training, demos |
| Robot over Wi-Fi (ESP32) | real: FluidNC on the ESP32, address `pancakebot.local` | real: Wi-Fi snapshot camera (`camera.url`) | the final product. See `docs/WIRELESS.md` |
| Robot over USB cable | real | real | fallback if Wi-Fi is a problem |
| Hardware-in-the-loop | **real controller** (or `scripts/fake_esp32.py`) | simulated from the controller's reported positions | bring-up *before batter is loaded* (Wi-Fi link, homing, timing) |

**No markers needed.** The camera is calibrated once by letting the machine pipe 9 batter dots
(**Calibrate camera** in the app). Before every pancake the camera finds the pan, and the design is
centred in it, because the robot has no base and the pan is never in quite the same spot.

```bash
.venv/bin/python scripts/fake_esp32.py          # pretend ESP32 on 127.0.0.1:2323 → HMI: Hardware-in-the-loop, 127.0.0.1:2323
.venv/bin/python scripts/hil_demo.py --fake     # same idea from the command line
```

### What the ESP32 does, and what the computer does

The computer (laptop now, the robot's Raspberry Pi later) plans every pancake, runs the camera and does all the
learning. The ESP32 runs FluidNC with `firmware/fluidnc/config.yaml` and owns the machine's own safety, so it holds
even if the computer crashes or sends a bad line:

* **Homing:** X and Y go to the front-left stops, and the two Y motors square the gantry on their own switches.
  There is no Z: the fixed nozzle passes about 20 mm over the pan wall on the way. After power-up it won't move until it has homed. The app homes it
  before its first move (and after any alarm or Stop); it never unlocks it with `$X`.
* **Soft limits:** it refuses any move outside the travel in `machine.json`, as a second check behind the app's own.
* **Buttons on the robot:** *Stop* pauses mid-stroke and *Start* resumes; the app waits as long as it's paused.
  *E-stop* halts at once (also wire it to cut motor power); the app ends the job with a message and homes again
  next time.
* **Valve (optional):** Rev G5 has none, so the pump reverses to stop drips. A pinch valve can go on digital output 0
  (`M62 P0` / `M63 P0`), switched in step with the motion.

To set up a controller: `python scripts/fluidnc_config.py`, fill in the `NO_PIN` pins for your board and the
values marked `MEASURE`, upload the file as `config.yaml` (FluidNC web UI → Files, or `$Xmodem/Receive=config.yaml`
from FluidTerm), and restart the ESP32. Regenerate it whenever `machine.json` changes; a test fails if you forget.
For bring-up before the limit switches are fitted, set `gcode.home_cmd` to `""`: the app then only unlocks the
controller and takes the gantry's current position as the origin.

## How the learning works (short version)

Every pancake is a trial. After each shade layer the head parks, the camera photographs the
griddle, and the vision code measures **bead width and lateral offset every 1 mm along every
stroke**. Three learners update:

1. **Class model (basis-function ILC).** Flow multiplier `m(s) = 1 + φ(s)·θ_class`, with features for
   bias, start transients (fast/slow), end transients (fast/slow), corner slow-down, and dots. The
   update is a regularized least-squares step using a nominal lag model as the learning filter. The
   features come from geometry, so what is learned on some words transfers to **new** words.
2. **Repeat model (pointwise ILC).** `u_{k+1}(s) = Q[u_k(s) − L·e_k(s+δ)]` per stroke, for a design printed over and over
   (a café's logo). It uses a phase lead δ = v·τ and a Gaussian Q-filter.
3. **Registration.** A least-squares XY offset from the lateral errors along the stroke normals.

Classes come from the customer survey: **logos/images (16/18)**, letters & numbers (8/18), simple shapes (7/18).
Size control (8/18) is a parameter of every class.

## Tests

```bash
.venv/bin/python -m pytest -q        # 87 tests, ~70 s: design, G-code, sim, vision + calibration, learning, LLM (mocked), Wi-Fi/serial/HIL, ESP32 homing/limits/buttons + FluidNC config, HMI + 3D replay + security
```

## Security

The app has **no login**: whoever can open the page can drive the robot. Keep it that way only on networks you control.

* By default the server listens on `127.0.0.1` (this computer only). `--host 0.0.0.0` opens it to the
  whole network; for demos use the pocket router / phone hotspot from `docs/WIRELESS.md`, not campus or café Wi-Fi.
* The server only answers to IP addresses, `localhost` and `*.local` names, and refuses POSTs coming from
  other websites. This blocks DNS-rebinding and cross-site attacks from pages you happen to visit. To open it
  through another name (e.g. Tailscale), start it with `--allow-host <name>`.
* Every G-code move is checked against `workspace_mm` before it is sent, and designs from the browser are
  validated (freehand points stay on the pancake; image ids can't name files outside `data/uploads/`). The ESP32
  enforces the same travel again with its own soft limits, and its Stop and E-stop buttons work without the app.
* FluidNC's Telnet port (23) has no password, and its fallback hotspot uses the default password `12345678`.
  Change it (`$AP/Password=...`) before a public demo.
* The repo is public: keep API keys in environment variables, never in `config/machine.json` or the code.
