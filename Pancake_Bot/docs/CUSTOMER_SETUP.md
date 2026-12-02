# Customer setup (planned)

**Status: planned, not built yet.** Today the app runs on a laptop (see the
[quick start](../README.md#quick-start-view-the-simulation)). This page describes what owning a Pancake Bot
should be like once the app runs on a Raspberry Pi inside the robot, and why each step is there. The work
is tracked in the *Connectivity* issue on GitHub.

## How it works

Each robot has its own Raspberry Pi in the electronics box. The Pi runs the whole app (web page, planner,
camera, learning) and sends G-code to the ESP32, which only moves the motors. The customer opens the
page on a phone over their home Wi-Fi. It looks like a website, but the robot itself serves it, the way a
router serves its settings page or OctoPrint serves a 3D printer's.

```
home Wi-Fi
┌──────────────────────────────────────────────────┐
│  phone / laptop browser                          │
│     │  http://pancakebot.local                   │
│     ▼                                            │
│  ┌─ robot ─────────────────────────────────┐     │
│  │  Raspberry Pi: web page, planner,       │     │
│  │  camera, learning (all the Python)      │     │
│  │     └── USB ──► ESP32 (FluidNC): motors │     │
│  └─────────────────────────────────────────┘     │
└──────────────────────────────────────────────────┘
```

What follows from that:

* No internet, no accounts and no monthly server cost. The Pi is a one-time part cost.
* Each robot only knows itself. No central website controls robots.
* Software updates have to reach each robot's Pi. The class project doesn't need this.
* Engineers keep developing on laptops as now. The Pi only runs the finished app.

A hosted copy of the simulation, if we set one up, is a separate thing: a public demo website that
controls no robot.

## One-time setup (about 10 minutes)

**1. Unbox and plug in.**
Put the robot on the counter, place the pan under the gantry, connect the batter supply and plug it in.
*Why:* the robot has no base, so the pan is never in exactly the same place. The camera finds it before
every pancake (step 10).

**2. Join the robot's setup network.**
The robot doesn't know the home Wi-Fi yet, so it creates its own network, e.g. `PancakeBot-7F3A`. A sticker
on the robot gives the network name and password. The customer joins it from their phone.
*Why:* the robot has no screen or keyboard, so the phone is its screen. Until the robot knows the home
network, its own hotspot is the only way to reach it. Each robot has its own password (not a shared
default like FluidNC's `12345678`), so nobody nearby can set up your robot before you do.

**3. The setup page opens by itself.**
*Why:* this is a captive portal, the same trick hotel Wi-Fi uses, so there's no address to type yet.

**4. Choose the home Wi-Fi.**
The page lists nearby networks. The customer picks theirs and types its password.
*Why:* after this, every phone and laptop in the house can reach the robot, and the phone keeps its
internet (while it's on the robot's hotspot, it has none). Enterprise networks such as eduroam aren't
supported; use a phone hotspot or a travel router instead (option C in [WIRELESS.md](WIRELESS.md)).

**5. Name the robot (optional).**
For example "Kitchen", which gives the address `pancakebot-kitchen.local`.
*Why:* two robots on one network (a café, or our demo) can't share one name.

**6. Set an owner PIN.**
Four to six digits. This is the only "login": no account, no email, no sign-up.
*Why:* without it, anyone on the home Wi-Fi (guests, roommates, a neighbour who knows the password) could
change settings or start a machine with a hot pan. A PIN instead of an account, because there's no company
server to keep accounts, and a PIN works without internet. Each phone remembers it after the first time.
Google sign-in was ruled out: Google only signs in to HTTPS addresses on public domains, which
`pancakebot.local` isn't, and it needs internet.

**7. Switch back to the home Wi-Fi.**
The robot joins the home network and turns its hotspot off. The page says "Reconnect to *HomeWiFi*, then
open `pancakebot-kitchen.local`", shows the robot's IP address, and suggests *Add to Home Screen*.
*Why:* the phone has to switch networks back, and this address is how you'll find the robot from now on.
The IP address is a backup because `.local` names don't work on every phone or router. The home-screen icon
makes it open full-screen, like an app.

**8. Hardware check.**
The robot homes (each axis moves until it finds its zero position), and the camera checks that it can see
the pan.
*Why:* this catches loose wiring, shipping damage or a blocked camera before any batter is used.

**9. Prime and calibrate.**
The customer loads batter and heats the pan. The robot fills the batter line, then pipes 9 dots, and the
camera measures where they landed.
*Why:* the camera has to learn how its pixels map to the robot's millimetres, and that differs in every
kitchen. This is the existing **Calibrate camera** step, so no printed markers are needed. It's done once,
and again only if the camera gets bumped. Filling the line first means the first stroke isn't empty.

## Everyday use

**10. Make a pancake.**
Open the home-screen icon. Describe the design ("happy birthday Bob") or build it (text, shapes, an uploaded
logo), check the preview, confirm the pan is in place, and press **Make it**. Watch the progress (with
**Stop** always visible), then flip when the app says so.
*Why the confirmation:* the gantry moves over a hot pan, so someone should be standing there, and a person
has to flip the pancake anyway. Before every pancake the camera finds the pan and centres the design on
it (already built).

**11. It gets better with use.**
The first few pancakes of a new kind of design may come out a little off, and the app says so ("Learning:
pancake 3 of this kind, improving").
*Why:* the learning is a main feature. Customers who expect it see it as the robot learning, not as a defect.

## Settings (PIN required)

* Change Wi-Fi (new router).
* Change the PIN or the robot's name.
* Reset learning or recalibrate the camera (new batter recipe, robot moved).
* Factory reset.

**Reset button on the robot** (hold for 10 seconds): erases the Wi-Fi settings and the PIN, and goes back to
step 2.
*Why:* with a forgotten PIN or a new router, the phone can no longer reach the robot, so there has to be a
way in that doesn't use the network. Having your hands on the robot also proves you own it.

## Not part of setup

* **No account or email.** The robot only talks to devices in the home.
* **No app-store download.** The app is a web page served by the robot.
* **No internet required.** Everything stays on the home network.

## Which Raspberry Pi

**Recommended: Raspberry Pi 5.** The 1 GB model is probably enough for the real robot, which doesn't run
the simulator (see the table below). Try it first and measure; choose 2 GB if memory is tight. All Pi 5 memory
sizes have the same speed. A Pi 4 also works but is slower. The Pi Zero models are not suitable.

Measured on a laptop (Apple M1 Pro, 30 Nov 2026), with the server running the simulation backend:

| | Peak memory | Time on the laptop |
|---|---|---|
| Server started | ~210 MB | 1.1 s |
| Design, preview and G-code | ~260 MB | 1.0 s |
| One full simulated pancake | ~530 MB | 3.6 s |

The real robot doesn't run the simulator, so its peak is lower, but it processes real camera images. Rough
speed compared with this laptop, from published single-core benchmarks: Pi 5 about 3× slower, Pi 4 about
10×, Pi Zero 2 W about 15×. Time the real numbers on a Pi before buying one for every robot.

* **Pi Zero / Zero W:** no. Its single-core 32-bit chip is far too slow for the camera processing.
* **Pi Zero 2 W:** not recommended. It has 512 MB of RAM, roughly 350–400 MB usable after the OS, and the
  server already needs about 260 MB just to design. Running out of memory mid-pancake would stop the head
  mid-stroke. It also has a single USB data port, so the ESP32 and the webcam would need a hub, and a 1 s
  preview here would take about 15 s.
* **Pi 4 / Pi 5:** enough memory, USB ports for the ESP32 and the webcam, and built-in Wi-Fi that can also
  run the setup hotspot.

## Open questions

* **Start button on the robot.** The phone sends the design, and the robot waits for someone to press a
  button on the machine. That proves someone is there, so starting a pancake wouldn't need the PIN and
  family members could use it freely. The PIN would protect only settings. Needs a button wired to the Pi
  (ME team).
* **Use without Wi-Fi.** An option in step 4 to stay on the robot's own hotspot, for places with no Wi-Fi.
  The phone has no internet while connected.
* **Batter, height and pan steps** (filling the bottle, priming the pump, setting the robot's height so the nozzle
  hovers ~6 cm above the pan, heating) are still to be written for the Rev G5 carriage.
* **Updates.** How new software reaches robots that customers already own.
