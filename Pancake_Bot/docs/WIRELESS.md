# Getting designs from the app to the ESP32 without a cable

The design app (HMI), vision and learning run on a computer: a laptop, or a Raspberry Pi
in the electronics box. The ESP32 on the robot runs on wall or battery power. Two
things must cross the gap wirelessly: **G-code to the ESP32**, and **camera frames
back** (the learning loop needs the camera).

## Recommendation

**Flash [FluidNC](https://github.com/bdring/FluidNC) on the ESP32 once.** It is open-source
GRBL-style motion firmware for the ESP32 with:
- Two-motor Y axis built in (the prototype has one Y motor on each side)
- Wi-Fi built in
- a Telnet G-code port (23)
- a web UI
- Wi-Fi settings you change by typing commands; no reflash needed

The app already speaks its protocol. In the HMI pick **Robot over Wi-Fi (ESP32)**, type
`fluidnc.local` (or its IP address), and press Connect.

Setting the robot up on a new Wi-Fi network takes about 2 minutes and needs **no reflash**:

1. Power the robot. If FluidNC can't join a known network, it creates its own hotspot called `FluidNC`
   (password `12345678`; this is `$WiFi/Mode=STA>AP`).
2. Join that hotspot from a phone or laptop and open `http://192.168.0.1`.
3. In its console, send `$Sta/SSID=YourNetwork` and `$Sta/Password=...`, set the name with `$Hostname=pancakebot`
   (`$System/Hostname=pancakebot` on some FluidNC versions; `$S` lists the settings), then restart.
4. From now on it joins that network as `pancakebot.local`. Put `pancakebot.local` in `config/machine.json → gcode.host`.

## The options

| | How it works | Setup for the user | Laptop keeps internet (for Claude)? | Effort for us |
|---|---|---|---|---|
| **A. ESP32 joins the venue's Wi-Fi** (recommended for home use) | FluidNC station mode; app connects to `pancakebot.local:23` | One-time, through FluidNC's fallback hotspot (above). No reflash | Yes | **Done**: built in |
| **B. ESP32 makes its own hotspot** | Laptop or phone joins the `FluidNC` network | None | **No**: a Mac can't be on two Wi-Fi networks, so the LLM falls back to offline mode unless the laptop has Ethernet or a phone tether | Done (same code, address `192.168.0.1`) |
| **C. Pocket travel router / phone hotspot** (recommended for the demo) | Both ESP32 and laptop join a network *you* control | Set the ESP32's Wi-Fi once (option A's steps) | Yes, through the router/phone | Done |
| D. Bluetooth (BLE) | App → BLE → ESP32 | Pairing | Yes | Custom firmware + slow link + Web Bluetooth doesn't work on iPhone. **Not recommended** |
| E. ESP-NOW with a USB dongle ESP32 on the laptop | ESP32-to-ESP32 radio, no Wi-Fi network at all | Plug in the dongle | Yes | Custom firmware on both boards, can't use stock FluidNC. Only worth it if campus Wi-Fi blocks everything |
| F. Cloud relay (MQTT) | App and ESP32 both talk to a cloud broker | Wi-Fi + account | Yes | Adds latency and a cloud dependency during motion. **Not recommended** |

**Watch out for campus Wi-Fi.** University networks (eduroam) often use WPA2-Enterprise logins
that the ESP32 can't easily join, and they isolate devices from each other. In that case the laptop
can't reach the ESP32 even when both are connected. That is why option **C** is the safe choice for
the demo: a $20 travel router or a phone hotspot.

## The camera has to be wireless too

The learning loop photographs the pan after every layer, so the camera can't be cabled to a
laptop on the other side of the room either:

* **ESP32-CAM or Seeed XIAO ESP32-S3 Sense** (~$10–15) on a short mast above the rear rail, on the same Wi-Fi.
  The stock "CameraWebServer" example serves a JPEG at `http://<camera>/capture`. Put that URL in
  `config/machine.json → camera.url`. Use the 2 MP / 1600×1200 setting: you need about 2 px/mm across the pan,
  and `scripts/camera_check.py` reports it.
* Alternatively, a Raspberry Pi in the electronics box with a USB webcam *and* the HMI on it. The robot
  then hosts its own app, and users open `http://pancakebot.local:8000` on their phone.

## What the software does over Wi-Fi

* Each shade layer is streamed as G-code over the TCP link. FluidNC buffers moves, so short Wi-Fi hiccups
  don't stop motion. A long dropout would pause the head mid-stroke and leave a blob. The simplest fix is a
  USB cable between the computer and the ESP32 (planned anyway once a Raspberry Pi sits in the electronics box,
  see `CUSTOMER_SETUP.md`). The alternative is uploading each layer to an SD card on the controller and running
  it there (`$SD/Run=...`). That needs a board with an SD slot. Don't use the ESP32's internal flash
  (`$LocalFS/Run`) for this: FluidNC says it's only for very short files like macros, and long files can crash it.
* Machine position comes back through GRBL `?` status reports on the same link, so the
  hardware-in-the-loop mode works over Wi-Fi as well.
* `scripts/fake_esp32.py` pretends to be the ESP32 on the network, so the whole Wi-Fi path can be tested with no hardware.
