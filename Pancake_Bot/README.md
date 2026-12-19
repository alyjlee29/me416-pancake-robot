# Working on Pancake Bot

Start with the [simulation walkthrough](../README.md#run-the-simulation). The commands below assume you're in `Pancake_Bot/` with the virtual environment active. Run `source .venv/bin/activate` on macOS or Linux, or `.\.venv\Scripts\Activate.ps1` in PowerShell.

## Follow a pancake through the code

1. **Design.** The [prompt parser](pancakebot/llm/intent.py) turns a request into a [DesignSpec](pancakebot/design/spec.py). The [layout code](pancakebot/design/compose.py) fits lettering, shapes, traced images or freehand lines inside the pancake.
2. **Plan.** The [planner](pancakebot/planner.py) mirrors the artwork for the flip and orders the strokes. The [G-code writer](pancakebot/gcode.py) starts the pump early to account for the time batter takes to reach the pan.
3. **Pour.** The [runner](pancakebot/runner.py) finds the pan, centers the design and sends one shade at a time to the [machine](pancakebot/machine/). The darkest details go first so they have the most time to brown.
4. **Measure.** After each shade, the carriage parks out of the way. The [vision code](pancakebot/vision/) compares the camera image with the previous frame and samples line width and position at 1 mm intervals.
5. **Learn.** The [learner](pancakebot/learning/learner.py) adjusts flow and alignment for the next pour. Class training looks for patterns across designs, such as excess batter at corners. Repeat training saves corrections along the strokes of one particular design.

The [web app](pancakebot/hmi/) uses FastAPI and plain JavaScript. The prompt parser works offline. Setting `ANTHROPIC_API_KEY` enables Claude for interpretation, with the offline parser as a fallback. Keep keys out of the repository.

## Tests and experiments

```bash
python -m pytest -q
python scripts/experiment.py --quick
```

The experiment writes to [results/](results/) and can replace the checked-in figures and summaries. Omit `--quick` for the full run. It scores the same unfamiliar designs before and after training, then runs a separate test with one repeated logo. The [learning-rate study](results/learning_study/summary.md) compares how different updates handle delays and changes in pump output.

Local uploads, learned parameters and camera calibrations live in `data/uploads/`, `data/learned/` and `data/calibration/`. The [sample logos](data/sample_logos/) are versioned because the experiments use them as inputs.

## Machine setup

| Mode | Motion | Batter and camera |
|---|---|---|
| Simulation (default) | G-code simulator | Simulated |
| Hardware-in-the-loop | Arduino over USB or an emulator | Simulated |
| Robot | Arduino over USB | Physical pump and USB webcam |

**Hardware-in-the-loop can move real motors.** Leave the pump unloaded when using a physical controller. To try the serial interface with the emulator alone, run `python scripts/hil_demo.py --fake`. For the web app, run `python scripts/fake_arduino.py` in a second terminal and select its port. On Windows, use `--tcp 2323` and enter `socket://127.0.0.1:2323`.

### Connecting the robot

Read the [firmware and wiring guide](firmware/grbl/README.md) before powering the motors. The Arduino Mega runs grbl-Mega-5X with a CNC Shield V3. Only X and Y home. The Z channel drives the peristaltic pump. The nozzle height is set by hand.

- Check travel, parking position and pump settings in [machine.json](config/machine.json). After changing GRBL settings, regenerate [settings.txt](firmware/grbl/settings.txt) and apply them with `python scripts/grbl_settings.py --apply --port <port>`.
- Use `python scripts/camera_check.py --list` to identify the overhead webcam and set `camera.index`. **Calibrate camera** dispenses nine dots of batter. Recalibrate after moving the camera or changing the frame height. The app locates the pan again before each pour.
- Use [the pump step test](scripts/sysid.py) to estimate lag and flow. The [carriage notes](docs/x_carriage/README.md) describe the dispenser and its travel limits.

The app's **STOP** control depends on the laptop and USB connection. Follow the firmware guide for the physical emergency stop and motor power cutoff.

### Updating the 3D models

The [models directory](pancakebot/hmi/static/models/) contains the gantry and carriage. Keep the part names in `prototype_nov30.glb` when exporting a new assembly. The [viewer](pancakebot/hmi/static/motion.js) uses those names to move the axes. To rebuild `x_carriage.glb` from assembly STLs, follow the instructions in [carriage_model.py](scripts/carriage_model.py). Its `--travel` option checks clearance.

## Security

**Anyone who can reach the app can operate the robot.** The default address, `127.0.0.1`, keeps access on the laptop. Only use `--host 0.0.0.0` on a private network you control. The server accepts IP addresses, localhost and local mDNS names. Use `--allow-host <name>` for another hostname. Host and origin checks do not authenticate users.
