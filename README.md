# Pancake Bot

https://github.com/user-attachments/assets/5e169b6a-b4d9-4f88-b7d7-9f0240a2d63a

For our ME 416 project, we built a robot that draws pictures in pancake batter. The trick is to draw backwards. The first lines spend the longest on the griddle, so they turn into the dark details. The robot pours the rest of the pancake over them, and you flip it to reveal the design.

<p align="center">
  <img src="Pancake_Bot/pancakebot/hmi/static/img/robot.png" width="45%" alt="CAD rendering of the robot">
  <img src="docs/media/bot.png" width="45%" alt="The finished robot">
</p>
<p align="center"><em>CAD design (left) and the finished robot over the pan (right)</em></p>

We wanted to know whether a robot could get better at pouring batter by looking at its last pancake. An overhead camera measures where each line landed and how wide it came out. The controller uses those measurements to adjust the pump and the path for the next pour.

## Run the simulation

You'll need Python 3.13. The simulator includes the gantry, pump and camera, so you can try the whole process without hardware or an API key.

From the repository root on macOS or Linux, run

```bash
cd Pancake_Bot
python3.13 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m pancakebot.hmi
```

On Windows, use PowerShell.

```powershell
cd Pancake_Bot
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pancakebot.hmi
```

Open [the simulation](http://127.0.0.1:8000/#sim) and leave the machine set to **Simulation**.

1. Type “I want a birthday cake for Bob” and click **Interpret**. Check the lettering and cake in the preview.
2. Click **Make it!** to watch the gantry pour the design. The simulated camera calibrates automatically on the first run.
3. Compare the pour with the target in **Camera check**. Try **Train** to see how the measurements change over several pancakes.

To explore the mechanism on its own, open [Design](http://127.0.0.1:8000/#design). You can move both axes and hide parts to see how the carriage fits together.

## What did the robot learn?

In [our simulation experiment](Pancake_Bot/results/summary.md), the clearest improvement came from pouring the same logo eight times. Its score rose from **87.1 to 93.1**. Learning a skill that carried over to unfamiliar designs was harder.

| Designs saved for testing | Score before training | Score after training |
|---|---:|---:|
| Shapes | 89.1 | 90.3 |
| Text | 87.9 | 87.9 |
| Logos | 90.2 | 86.1 |

On unfamiliar logos, the outlines still matched closely, but line-width error rose from 19% to 26%. We also [compared learning rates](Pancake_Bot/results/learning_study/summary.md) to see how the controller handled a slow pump or a change in flow. The pump model uses estimates, so these results describe the simulator.

## Hardware

![Motion control block diagram](hardware/motion-controller/exports/block_diagram.svg)

An Arduino Mega 2560 runs grbl-Mega-5X and drives four NEMA 17 steppers through a CNC Shield V3: X, two Y motors moving as one, and the batter pump on Z. The laptop plans each pancake and streams G-code over USB, and the camera closes the loop between pours.

[Schematic, pin map and BOM →](hardware/motion-controller/README.md)
<p align="center">
  <img src="docs/media/WIP.jpg" width="50%" alt="Electronics bring-up on the bench">
</p>
<p align="center"><em>Bench bring-up: motors and drivers tested at 12 V from a bench supply, with driver current set using a multimeter</em></p>

## Explore the project

- [Software guide](Pancake_Bot/README.md) covers the code, tests and experiments.
- [Motion controller hardware](hardware/motion-controller/README.md) has the KiCad schematic, signal table and BOM.
- [Carriage design](Pancake_Bot/docs/x_carriage/README.md) shows how the bottle, pump and nozzle fit on the gantry.
- [Project plan](Pancake_Bot/docs/PROJECT_PLAN.md) connects the [course brief](Pancake_Bot/docs/project-brief.txt) and [customer survey](Pancake_Bot/docs/customer-survey.csv) to the design.
- [Arduino setup](Pancake_Bot/firmware/grbl/README.md) covers wiring, firmware and first motion. Read it before connecting the robot. The controller uses its Z channel for the pump, so standard Z homing would run the pump.
