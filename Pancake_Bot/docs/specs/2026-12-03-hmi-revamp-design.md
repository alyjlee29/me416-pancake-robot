# HMI revamp: Home, About, Sim, Design

Date: 2026-12-03 · Branch: `HMI`, on top of `Hardware_switch` (PR #9, Arduino over USB).

## Why

The HMI is three dense engineering tabs. It will be live-demoed to the class from one laptop, and the
professor may clone the repo and run it himself. It should look professional, be easy to navigate, show off
the decorating side of the robot, and hide what a visitor doesn't need.

## Goals

- Four pages: **Home**, **About**, **Sim**, **Design**. Every page but Home has a top banner with the four tabs.
- Sim = tab 1 (design, learning) + tab 3 (3D replay), simplified. Design = tab 2 (3D robot), simplified.
- The robot can only be commanded from Sim. While a job runs, the other tabs are locked and STOP is on screen.
- Accuracy and precision of results are shown in the engineering sense (see Results).
- Pancake palette, refined ("Maple syrup").

## Non-goals

- No change to planning, G-code, simulation, learning control or the machine backends.
- Not a phone layout. Laptop and projector first; columns only need to stack on narrow windows.
- Electrical hardware on the Design page: later, once the team's schematic exists.
- Final MechE dimensions: later; the numbers stay as they are in `motion.js` and `config/machine.json`.

## Anti-goals

- Anything that stops G-code reaching the Arduino offline. Only the web fonts may need internet, and the page
  must still work (with fallback fonts) without it.
- A build step, a framework or new Python dependencies. Teammates and the professor run it from the README.
- Losing a working feature by accident: every control dropped from view below is dropped on purpose.

## Constraints

- Vanilla JS, no build; three.js stays vendored. Same FastAPI server, same `/api/*` routes plus the additions below.
- Public repo: keep `esc()` on every non-constant `innerHTML` string; bound any new request fields.
- `Hardware_switch` may still change in review: rebase `HMI` onto it before opening the PR.

## Approaches

1. **Reshape the existing single page (chosen).** One `index.html` with four page sections, hash routing as today.
   Design state, 3D viewers and the tab lock carry across pages; existing element IDs, tests and wiring are reused.
2. Separate HTML files per page. Tidier files, but each tab switch reloads the page and the 3D model, the in-progress
   design must be persisted between pages, and the tab lock is harder.
3. A framework (React/Vite). Rejected: adds a build step and Node for everyone who runs it.

## Look

- **Palette "Maple syrup"** (CSS variables): bg `#f8efe2`, bg2 `#ead6b8`, card `#fffaf2`, ink `#2e1c10`, muted `#7d6046`,
  accent `#8a3f12`, accent-ink `#fff6e8`, gold `#d39436`, gold-dk `#9c5d1e`, light `#f1d9a6`, line `#e3cfae`,
  stop `#b3261e`, ok `#4f7a2a`. The design shades (`--dark`, `--medium`, `--light`) map to gold-dk / gold / light.
  The 3D stage background is warmed to match (`--stage`, about `#efe5d6`). One palette; the current dark-mode override is removed.
- Rounded everything: pill buttons and tabs (`border-radius: 999px`), cards 18 px.
- Fonts (Google Fonts link): the six title fonts below plus Playfair Display italic 700 for the banner wordmark and page
  headings. Body text stays `system-ui`.

## Pages

### Routing

Hash routes `#home` (default, also no hash), `#about`, `#sim`, `#design`. Old links map: `#learning` and `#combined`
→ `#sim`, `#mechanics` → `#design`. `?prompt=...` (QR code at a demo table) opens `#sim` and interprets the prompt.

### Banner (all pages but Home)

Left: small pancake mark + "Pancake Decorator" wordmark (Playfair italic). Then pill tabs Home · About · Sim · Design,
current one filled. Right: machine status chip (dot + "Simulation · ready", "Robot (Arduino) · Idle", "… · making a
pancake", GRBL-settings warning, as the current `machinePill`). The "LLM:" pill is removed (the Describe tab already
shows which parser answered). The stale-server banner stays, under the banner.

**Lock strip:** while `status.busy`, a strip appears under the banner: what is running (from the latest event:
"Making “<title>”", "Training <n> <class> pancakes", "Calibrating camera"), a progress bar where known
(layer i of n), "tabs unlock when it's done", and a red **STOP** pill (`POST /api/stop`). This replaces the header STOP.

**Tab lock:** while busy, every banner tab except Sim is disabled, a `hashchange` to another page is reverted to
`#sim`, and a reload while busy lands on `#sim`. If a job starts while this window is on another page (e.g. a second
window started it), it switches to Sim. Unlocks when `busy` goes false (job done, stopped, or error).

### Home (no banner, full viewport)

- Centered: a small pancake (≈104 px) left of a two-line title "Pancake" / "Decorator" (second line indented ≈1.3 em,
  accent colour). The pair sits ≈48 px right of centre.
- Every 3.6 s the title cross-fades into the next font over 1.1 s (outgoing: fade, blur 10 px, scale .96, letter-spacing
  +.06 em; incoming reverses). Fonts, in order: Pacifico, Playfair Display Italic 700, Lobster, Fredoka 600,
  Great Vibes (larger size), Abril Fatface.
- On the same beat the pancake morphs (1.1 s, eased) through circle → heart → star → flower: two-tone gold top with a
  darker rim and a butter pat. Outlines are resampled to the same point count by arc length and interpolated.
- `prefers-reduced-motion`: no cycling, no morph, no scroll; first font and the circle.
- Offline: cycle only the fonts that loaded (`document.fonts`); if none did, the title stays still in the fallback font.
- Three pill buttons: About · **Simulation** (filled) · Design.
- Bottom-left: team names scroll left in a loop inside a strip ≈40% of the width, fading at both ends. Names live in
  `index.html` as a plain `<ul id="team">` the user edits; JS duplicates the row for a seamless loop.
- Bottom-right: "© 2026 Pancake Decorator".

### About

Static content, first draft (the user will reword):
hero (heading, two-sentence description, picture of the robot), "How it works" (four cards: Design, Plan, Pour,
Check & learn), "Using the simulation" (five numbered steps including the tab lock and STOP), and a card pointing to
the Design tab with spec chips (Arduino Uno + CNC Shield, GRBL 1.1, USB webcam, peristaltic pump, ≈290 × 225 mm travel,
80–200 mm pancakes). The picture is a static PNG render of the 3D model in `static/img/`.

### Sim

Header: "Simulation" + one-line description. Right: **machine bar** (pill): machine select (Simulation / Robot
(Arduino over USB, webcam) / Hardware-in-the-loop), the port box with its datalist (only when not Simulation),
Connect, and a **⋯** menu with Calibrate camera, Download G-code, Clear griddle, Reset learning… (confirm).
All of these keep the `Hardware_switch` behaviour (`/api/ports`, warnings, `#plantNote` as a tooltip).

Row 1, two columns (≈1.5 : 1):

- **Robot card** (tab 3's Combined viewer):
  - 3D stage, **no labels and no Labels button**. Toolbar: Front-left, Pan close-up, Front, Side, Top, Toolpath,
    See-through. **⤢ fullscreen** button top-right: Fullscreen API on the stage element (toolbar and HUD come along),
    toggles to ⤡, Esc exits. HUD bottom-left as today.
  - Player: play/pause, timeline with layer bands, time, speed.
  - Layer steps (done / now / next) from `#c-steps`, as three compact cards.
  - Live numbers from `#c-now` in a three-column grid (nozzle X/Y, gantry Y, X carriage, nozzle height,
    pump command, batter out / bottle).
  - Dispenser flow strip (`#c-flow`), ≈80 px tall, one-line caption.
  - Planned motion of the current design loads automatically (as tab 3 does today); the "Planned motion" button and
    the "play automatically" checkbox go (always auto-play a new pancake).
- **Design card** (tab 1's design inputs): segmented tabs Describe · Text · Shapes · Logo · Draw (same behaviour),
  a small "Start over" link, a **large preview** (≈270 px, centred), stats row (pour time, batter, art class, size, and
  the refill warning), design warnings list, pancake shape + size, learning mode + **Make it!** (one button; replaces
  `#make` and `#c-make`).

Row 2, three columns:

- **Camera check**: the camera image with small toggles Target vs actual (default) · Camera · Served (sim),
  caption "green = planned · red = where the batter landed".
- **Iterative learning**: score-per-pancake chart(s) for classes with trials (existing `drawCharts(onlyTrained)`),
  Train class select + count + **Train**.
- **Results** (last 5 pancakes on this machine backend): four tiles —
  **Accuracy** (mean line error, mm), **Precision** (± sample standard deviation of line error between those
  pancakes, mm; "–" until 2 pancakes), **Line width** (mean % off target), **Score** (latest, /100). Once there are
  more than 5 pancakes, accuracy and precision also show "▼ from X" against the first 5 since the last reset.

Dropped from view on purpose: tab 1's machine card camera tabs and event log, result text, θ table, mirror toggle and
legend; tab 3's frame-fit check, "Now" rail card layout, Make/Train duplicates and planned-motion button.
Remove their DOM; delete or guard the JS that fills them so nothing throws.

### Design

Header "Design" + "The whole robot in 3D. Drag to orbit, scroll to zoom, and slide the axes to see how it moves."

- **3D stage** (tab 2's Mechanics viewer) showing **today's robot**: the 30 Nov frame with the **Rev G5 batter carriage**
  (`buildRevG5()`) in place of `OLD_XCAR` (hidden). The Rev G5 group follows the X/Y sliders exactly as Combined
  places it (`CARRIAGE + (dx, dy)`). Toolbar: Front-left, Rear-right, Front, Side, Top, Labels (on by default), ⤢ fullscreen.
- **Labels**: tab 2's `LABELS` minus X carriage / Z motor / Z spool, plus Rev G5 X carriage, Bottle, Pump (Rev J),
  Nozzle (fixed, no Z) positioned on the carriage (function positions, as Combined does).
- **Sliders** under the stage: gantry along Y, carriage along X (same ranges and readouts as tab 2).
- **Right rail**: Show (group toggles; "X carriage + Z" becomes "Batter carriage" and toggles the Rev G5 group; the
  CAD 10″ reference pan stays as "Pan"), Parts colour key (old carriage rows replaced by Rev G5, pump, bottle;
  colours read from the meshes), Key numbers (frame outside, clear travel, rail tops above table, nozzle above pan,
  belts).
- Dropped: "Mismatches and open items" and the project file list.

## Server changes

- `TrialMeasurement.line_err_mm`: mean absolute lateral offset (`StrokeMeasurement.lateral`, mm) over valid, finite
  samples of all strokes; `None` if none. Computed in `finalize()`, included in `summary()`.
- Learner: append `score`, `line_err_mm` and `width_rel_rmse` to each `machine.history` entry (one per pancake).
- `/api/learning`: add `trials`: the last 50 machine-history entries as `{score, line_err_mm, width_err}`;
  entries saved before this change have `null`s and are skipped by the Results tiles.

## Tests

- `test_hmi.py`: after a run, `status.last.line_err_mm` is a positive float and `/api/learning` has one `trials`
  entry with it; existing tests keep passing (`motion.js`, assets, motion playback).
- A served-page check that `/` contains the four page sections and the team list.
- Manual pass in a browser: each page, routing (including old hashes), tab lock + STOP during a sim run, fullscreen
  on both viewers, reduced motion, no console errors.

## Docs

Update `Pancake_Bot/README.md` (the "three tabs" section → four pages) and any tab references in
`docs/CUSTOMER_SETUP.md`. Terse.

## Left to the builder

File split inside `static/` (e.g. a `home.js`), exact spacing and breakpoints, icons, how the About render is
produced, the lock-strip progress source, chart styling details, and the exact Parts/Key-number rows.

## Later

- MechE's final dimensions: update `motion.js` CAD facts and `config/machine.json`.
- Electrical schematic: add electronics placement and wire routing to the Design page (new group + labels).
- Team names: the user edits `<ul id="team">` in `index.html`.
