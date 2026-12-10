# Customer setup (planned)

**Status: planned.** This page describes what owning a Pancake Bot should be like, and why each step is
there. Today engineers run the same app from a clone of this repo (see the
[quick start](../README.md#quick-start-view-the-simulation)); a one-click installer for customers isn't built yet.

## How it works

The customer's own laptop runs the whole app (web page, planner, camera, learning). The robot has no
computer of its own. Its Arduino moves the motors and the pump, and takes G-code from the laptop over a USB
cable. A USB webcam on a mast over the pan plugs into the laptop too. The app opens in the laptop's browser,
the way a 3D printer's slicer or a CNC sender does.

```
┌─ laptop ───────────────────────────┐        ┌─ robot ──────────────────────────────┐
│  browser: http://127.0.0.1:8000    │  USB   │  Arduino Mega + CNC shield (GRBL):   │
│  app: planner, camera, learning ───┼───────►│  X/Y motors, batter pump, switches,  │
│                                  ◄─┼────────┤  Stop / Start / E-stop buttons       │
│                                    │  USB   │  webcam on the mast, over the pan    │
└────────────────────────────────────┘        └──────────────────────────────────────┘
```

What follows from that:

* No Wi-Fi setup, no accounts, no internet and no monthly server cost. The robot works wherever the laptop is.
* The robot is cheap: it has no computer or screen, only the Arduino.
* Nobody else on the network can reach the robot. By default the app only answers the laptop itself.
* The laptop has to stay with the robot, plugged in and awake, while a pancake is being made.

## One-time setup (about 10 minutes)

**1. Unbox and plug in.**
Put the robot on the counter and the pan under the gantry. Plug in the robot's power supply, then its USB cable
and the webcam's USB cable to the laptop.
*Why:* the robot has no base, so the pan is never in exactly the same place. The camera finds it before
every pancake (step 8).

**2. Install and open the app.**
Install the app on the laptop and open it. The page opens in the browser at `http://127.0.0.1:8000`.
*Why:* the app is a web page served by the laptop itself, so there is no app store and no sign-up. It works
on Mac, Windows and Linux.

**3. Connect to the robot.**
In *Machine*, pick *Robot* and press *Connect*. The app finds the robot's port by itself; with two boards
plugged in, it lists the ports to choose from.
*Why:* every laptop names USB ports differently (`/dev/cu.usbmodem…` on a Mac, `COM3` on Windows), and
customers shouldn't have to know which is which. The Arduino is recognised by its USB id.

**4. The app checks the robot's controller.**
It reads the Arduino's firmware build and settings. If they don't match this robot (a fresh or replaced
Arduino), the app says so, and a button writes the right settings.
*Why:* the controller enforces the robot's own limits (travel, speeds, homing). They have to match the
robot before anything moves. *(The button is planned; today an engineer runs `scripts/grbl_settings.py --apply`.)*

**5. Pick the camera.**
The app shows a photo from each camera on the laptop. The customer taps the one that looks down at the pan.
*Why:* a laptop's own camera is usually the first one, so the default would show the customer's face.
*(Planned; today `scripts/camera_check.py --list` saves the photos and an engineer sets `camera.index`.)*
On a Mac the first time asks to allow the camera, as for any video call.

**6. Hardware check.**
The robot homes (each axis moves until it finds its switch), and the camera checks that it can see the pan.
*Why:* this catches loose wiring, shipping damage or a blocked camera before any batter is used.

**7. Prime and calibrate.**
The customer loads batter and heats the pan. The robot fills the batter line, homes, photographs the empty pan
from the front-left corner (out of the camera's view), pipes 9 dots, and photographs them from the same spot.
*Why:* the camera has to learn how its pixels map to the robot's millimetres, and that differs in every
kitchen. This is the existing **Calibrate camera** step, so no printed markers are needed. It's done once,
and again only if the camera gets bumped. Filling the line first means the first stroke isn't empty.

## Everyday use

**8. Make a pancake.**
Open the app, connect, and describe the design ("happy birthday Bob") or build it (text, shapes, an uploaded
logo). Check the preview, confirm the pan is in place, and press **Make it**. Watch the progress (with **Stop**
always visible), then flip when the app says so.
*Why the confirmation:* the gantry moves over a hot pan, so someone should be standing there, and a person
has to flip the pancake anyway. Before every pancake the camera finds the pan and centres the design on
it (already built). The Stop and E-stop buttons on the robot work even if the laptop freezes.

**9. It gets better with use.**
The first few pancakes of a new kind of design may come out a little off, and the app says so ("Learning:
pancake 3 of this kind, improving").
*Why:* the learning is a main feature. Customers who expect it see it as the robot learning, not as a defect.

## Settings

* Reset learning or recalibrate the camera (new batter recipe, robot moved, camera bumped).
* Choose a different camera or robot port.
* Show the app on a phone: `--host 0.0.0.0` makes it reachable from other devices on the same network. It has
  no login, so only on a home network or a phone hotspot (see [Security](../README.md#security)).

## Not part of setup

* **No account or email.** The app only talks to the robot on the USB cable.
* **No Wi-Fi setup** on the robot. It has no network connection at all.
* **No internet required.** Everything runs on the laptop.

## Open questions

* **Installer.** Today the app needs Python and a terminal. Customers need a double-click installer
  (for example a packaged app per operating system).
* **Start button on the robot.** The laptop sends the design, and the robot waits for someone to press its
  Start button. That would prove someone is at the pan. GRBL's cycle-start pin could do it.
* **Laptop sleep.** A laptop that goes to sleep mid-pancake stops the robot. The app should keep the laptop
  awake while a job runs.
* **Batter, height and pan steps** (filling the bottle, priming the pump, setting the robot's height so the nozzle
  hovers ~6 cm above the pan, heating) are still to be written for the batter carriage.
* **Updates.** How new software reaches customers' laptops.
