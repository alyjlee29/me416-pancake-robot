# Motion controller hardware

Schematic of the robot's motion electronics as built: an Arduino Mega 2560 with a CNC Shield V3, four stepper drivers, four NEMA 17 motors and two home switches. Firmware setup and bring-up are in [`Pancake_Bot/firmware/grbl/README.md`](../../Pancake_Bot/firmware/grbl/README.md).

Electronics integration and documentation: Alyssa Lee.

## Block diagram

![Block diagram](exports/block_diagram.svg)

## Schematic

![Schematic](exports/motion_controller.svg)

[Schematic PDF](exports/motion_controller.pdf) · [BOM](exports/bom.csv)

## Overview

| Block | Part | Notes |
|---|---|---|
| Controller | Arduino Mega 2560 | grbl-Mega-5X with the shield's pin map, USB serial at 115200 baud |
| Driver carrier | CNC Shield V3 | Shared enable on D8; A slot cloned from Y by jumpers |
| Drivers | 3 × A4988, 1 × TMC2209 V1.3 | Microstepping set by jumpers, current set by Vref |
| Motors | 4 × NEMA 17 | X, two Y motors moving as one, batter pump on Z |
| Supply | 12 V | Shield terminal is rated 12–36 V |

## Signals

| Axis | Slot | Driver | Microstep | STEP | DIR | EN |
|---|---|---|---|---|---|---|
| X | X | A4988 | 1/16 | D2 | D5 | D8 |
| Y (motor 1) | Y | TMC2209 | 1/16 | D3 | D6 | D8 |
| Y (motor 2) | A | A4988 | 1/16 | D3 (JP1) | D6 (JP2) | D8 |
| Pump | Z | A4988 | 1/2 | D4 | D7 | D8 |

Home switches: X- on D9, Y- on D10. Both are normally closed and switch to GND, and the firmware inverts them, so a broken wire reads as pressed.

## Files

| File | Contents |
|---|---|
| `motion_controller.kicad_pro`, `motion_controller.kicad_sch` | KiCad 7 project and schematic |
| `Robot.kicad_sym`, `sym-lib-table` | Project symbol library (Mega 2560 block, driver module) |
| `block_diagram.drawio` | Block diagram source (open at app.diagrams.net) |
| `exports/` | Block diagram and schematic as SVG/PNG, schematic PDF, BOM |

Open `motion_controller.kicad_pro` in KiCad 7 or later.
