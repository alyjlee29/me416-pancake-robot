# HMI Revamp Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the three engineering tabs with a four-page site (Home, About, Sim, Design) that demos well and hides what visitors don't need.

**Architecture:** Same single page (`static/index.html`) with four `<section>`s and hash routing in `app.js`; `motion.js` keeps both 3D viewers (Combined → Sim, Mechanics → Design). One small server addition (per-pancake line error) feeds the Results tiles.

**Tech Stack:** FastAPI, vanilla JS (no build), vendored three.js, Google Fonts, pytest.

**Spec:** `Pancake_Bot/docs/specs/2026-12-03-hmi-revamp-design.md` (read it first; values below are copied from it).

All paths below are relative to `Pancake_Bot/`. Static files are in `pancakebot/hmi/static/`. Run tests with
`.venv/bin/python -m pytest -q`; baseline on this branch is **99 passed**. For browser checks, run the server with
`.venv/bin/python -m pancakebot.hmi --port 8765` and drive `http://127.0.0.1:8765/` with Playwright (stop the server after).

## Global Constraints

- No build step, framework or new Python dependency; three.js stays vendored.
- Every non-constant string put into `innerHTML` goes through `esc()` (`PB.esc` in `motion.js`).
- G-code to the Arduino must keep working offline; only web fonts may need internet, and the page must work with fallback fonts.
- Palette "Maple syrup": bg `#f8efe2`, bg2 `#ead6b8`, card `#fffaf2`, ink `#2e1c10`, muted `#7d6046`, accent `#8a3f12`, accent-ink `#fff6e8`, gold `#d39436`, gold-dk `#9c5d1e`, light `#f1d9a6`, line `#e3cfae`, stop `#b3261e`, ok `#4f7a2a`; `--dark/--medium/--light` = gold-dk/gold/light; `--stage` ≈ `#efe5d6`. No dark-mode override.
- Pills/tabs `border-radius: 999px`; cards 18 px. Headings and wordmark: Playfair Display italic 700. Body: `system-ui`.
- Comments and docs terse: one line if it fits.
- Commit after each task on branch `HMI` (local; no push, no PR).

## Review Focus

1. **Reload or open a link while a job runs** → lands on Sim, other tabs locked (Task 5).
2. **Old links `#learning`, `#combined`, `#mechanics`, or an unknown hash** → Sim, Sim, Design, Home (Task 2).
3. **Learned-params files saved before this change** (history entries with no line error) → `/api/learning` works and Results show "–", never `NaN` (Tasks 1, 4).
4. **A job fails or the server warns mid-run** (the event log is gone) → the error/warning still reaches the user (Task 5).
5. **No internet** (Google Fonts blocked) → no console errors; title stays still in a fallback font; everything else works (Task 3).

---

### Task 1: Per-pancake line error and `/api/learning` trials

**Files:**
- Modify: `pancakebot/vision/metrics.py` (`TrialMeasurement`, `finalize`, `summary`)
- Modify: `pancakebot/learning/learner.py` (`update_from_trial`, machine history append)
- Modify: `pancakebot/hmi/server.py` (`/api/learning`)
- Test: `tests/test_sim_vision.py`, `tests/test_hmi.py`

**Interfaces:**
- Produces: `TrialMeasurement.line_err_mm: float | None`; `summary()["line_err_mm"]` (rounded to 3); machine history entries gain `score`, `line_err_mm`, `width_err`; `GET /api/learning` gains `trials: [{score, line_err_mm, width_err}]` (last 50, values may be `null`).

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_sim_vision.py
def test_line_error_is_mean_abs_lateral():
    from pancakebot.vision.metrics import StrokeMeasurement, TrialMeasurement, finalize
    z = np.zeros(4)
    sm = StrokeMeasurement("text", "line", "", 20.0, 3.5, np.zeros((4, 2)), np.zeros((4, 2)), z + 3.5,
                           np.array([0.5, -1.0, np.nan, 3.0]), np.array([True, True, True, False]), z)
    m = finalize(TrialMeasurement(strokes=[sm]))
    assert m.line_err_mm == pytest.approx(0.75)          # NaN and invalid samples skipped
    assert m.summary()["line_err_mm"] == 0.75
    assert finalize(TrialMeasurement()).line_err_mm is None
```

```python
# tests/test_hmi.py
def test_results_metrics(client):
    client.post("/api/run", json={"spec": {"text_lines": ["HI"], "diameter_mm": 100}, "mode": "class"})
    wait_idle(client)
    last = client.get("/api/status").json()["last"]
    assert 0 < last["line_err_mm"] < 5
    t = client.get("/api/learning").json()["trials"]
    assert len(t) == 1 and t[0]["line_err_mm"] == pytest.approx(last["line_err_mm"], abs=1e-3)
    assert t[0]["score"] == pytest.approx(last["score"], abs=0.1) and t[0]["width_err"] is not None


def test_learning_reads_old_history(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    (tmp_path / "learned").mkdir()
    (tmp_path / "learned" / "params_sim.json").write_text(json.dumps(
        {"machine": {"offset_mm": [0, 0], "history": [{"t": 0, "offset_meas": None}]}}))
    c = TestClient(server.create_app(), base_url="http://127.0.0.1:8000")
    assert c.get("/api/learning").json()["trials"] == [{"score": None, "line_err_mm": None, "width_err": None}]
```

(Add `import json` to `tests/test_hmi.py`; check `tests/test_sim_vision.py` imports `numpy as np` and `pytest`.)

- [ ] **Step 2: Run them to verify they fail**

Run: `.venv/bin/python -m pytest -q tests/test_sim_vision.py::test_line_error_is_mean_abs_lateral tests/test_hmi.py::test_results_metrics tests/test_hmi.py::test_learning_reads_old_history`
Expected: 3 failed (`line_err_mm` attribute / `trials` key missing).

- [ ] **Step 3: Implement**

- `metrics.py`: field `line_err_mm: float | None = None`; in `finalize()` set it to the mean of `abs(sm.lateral)` over `sm.valid & np.isfinite(sm.lateral)` across all strokes (`None` if no samples); add `"line_err_mm": r(self.line_err_mm)` to `summary()`.
- `learner.py`: the `machine.history` append also stores `"score": meas.score, "line_err_mm": meas.line_err_mm, "width_err": meas.width_rel_rmse`.
- `server.py` `/api/learning`: add `"trials": [{"score": h.get("score"), "line_err_mm": h.get("line_err_mm"), "width_err": h.get("width_err")} for h in d["machine"]["history"][-50:]]`.

- [ ] **Step 4: Run the tests to verify they pass**

Run: same command as Step 2. Expected: 3 passed. Then `.venv/bin/python -m pytest -q` → 102 passed.

- [ ] **Step 5: Commit**

```bash
git add pancakebot/vision/metrics.py pancakebot/learning/learner.py pancakebot/hmi/server.py tests/test_sim_vision.py tests/test_hmi.py docs/specs docs/plans
git commit -m "Report each pancake's line error for the Results tiles"
```

---

### Task 2: Palette, banner, four pages and routing

Move the existing tab content into the new page sections unchanged (later tasks rebuild each page), so the app works after this task.

**Files:**
- Modify: `static/index.html`, `static/app.js` (pages block, boot), `static/motion.js` (`onPage`), `static/style.css` (`:root`, header/banner)
- Test: `tests/test_hmi.py`

**Interfaces:**
- Produces: sections `#page-home`, `#page-about`, `#page-sim`, `#page-design`; `<header id="banner">` with `<nav id="pageTabs">` (buttons `data-page="home|about|sim|design"`) and status chip `#machinePill`; `showPage(name: string)`; any element with `data-go="<page>"` navigates; `pb:page` event detail is `"home"|"about"|"sim"|"design"`; `window.pancake.page`.
- Consumes: nothing new.

- [ ] **Step 1: Write the failing test**

```python
def test_pages_served(client):
    html = client.get("/").text
    for i in ("page-home", "page-about", "page-sim", "page-design", "pageTabs", "banner"):
        assert f'id="{i}"' in html, i
    assert "fonts.googleapis.com" in html and "<title>Pancake Decorator</title>" in html
    assert 'id="llmPill"' not in html
```

- [ ] **Step 2: Run it to verify it fails**

Run: `.venv/bin/python -m pytest -q tests/test_hmi.py::test_pages_served` → FAIL (`page-home` missing).

- [ ] **Step 3: Implement**

- `index.html`: `<title>Pancake Decorator</title>`; Google Fonts `<link>` for `Abril+Fatface`, `Fredoka:wght@600`, `Great+Vibes`, `Lobster`, `Pacifico`, `Playfair+Display:ital,wght@1,700` (`display=swap`, with preconnects). Empty `<main id="page-home">` (Task 3) and `<section id="page-about">` (Task 9). Banner: pancake mark SVG + "Pancake Decorator" wordmark, `#pageTabs`, `#machinePill` chip (dot + text), and keep `#estop` here until Task 5. Drop `#llmPill`. Keep `#staleBanner` right under the banner. `#page-sim` wraps today's `#view-learn` and `#view-combined` content; `#page-design` wraps `#view-motion` content (drop their `hidden` attributes; the section is what gets hidden).
- `app.js`: `PAGES = {home: "page-home", about: "page-about", sim: "page-sim", design: "page-design"}`, `LEGACY = {learning: "sim", combined: "sim", mechanics: "design"}`; `showPage` maps legacy names, sends unknown names to `home`, hides `#banner` on home, writes the hash (no hash for home on first load), dispatches `pb:page`. Bind `[data-go]` clicks. `?prompt=` calls `showPage("sim")` before interpreting. Remove the `#llmPill` boot line.
- `motion.js` `onPage`: `"design"` drives the Mechanics viewer, `"sim"` the Combined viewer.
- `style.css`: Maple `:root` variables (Global Constraints), delete the `prefers-color-scheme: dark` block, keep `--danger` as `#b3261e` for existing uses; banner and pill-tab styles (current tab filled with bg2).

- [ ] **Step 4: Verify**

Run the test → PASS. Browser: `/` shows an empty Home with no banner; `/#about` shows the banner with About filled; `/#combined` becomes `#sim` and its 3D model loads; `/#mechanics` becomes `#design`; `/#nope` shows Home; no console errors.

- [ ] **Step 5: Commit** — `git commit -am "Four-page shell: Maple palette, banner, hash routing"`.

---

### Task 3: Home page

**Files:**
- Create: `static/home.js` (classic script, loaded after `app.js`)
- Modify: `static/index.html` (`#page-home`), `static/style.css`
- Test: `tests/test_hmi.py`

**Interfaces:**
- Consumes: `data-go` navigation and the `pb:page` event (Task 2).
- Produces: `#team` (`<ul>` the user edits), `#homeTitle`, `#homePan`.

- [ ] **Step 1: Write the failing test**

```python
def test_home_page(client):
    html = client.get("/").text
    assert 'id="team"' in html and 'id="homeTitle"' in html and "/static/home.js" in html
    assert "© 2026 Pancake Decorator" in html
    assert client.get("/static/home.js").status_code == 200
```

- [ ] **Step 2: Run it to verify it fails** → FAIL.

- [ ] **Step 3: Implement**

Layout (full viewport, no banner): centred row of `#homePan` (≈104 px SVG: shadow ellipse, rim path in gold-dk offset down, top path in gold, highlight path at 0.62 scale in light at 55% opacity, butter-pat rect) and `#homeTitle` (two lines "Pancake" / "Decorator", second line indented 1.3 em in accent, 66 px), the row shifted `translateX(48px)`. Below, pill buttons `data-go="about"` About, `data-go="sim"` **Simulation** (filled accent), `data-go="design"` Design, with a soft shadow and 2 px hover lift. Footer: `#team` (`<li>Aryan Kumar</li><li>Teammate 2</li><li>Teammate 3</li><li>Teammate 4</li>`) in a strip 42% wide with a 12% fade mask at both ends; right: "© 2026 Pancake Decorator".

`home.js`:
- Fonts, in order: `Pacifico`; `'Playfair Display'` italic 700; `Lobster`; `Fredoka` 600; `'Great Vibes'` at 78 px; `'Abril Fatface'`. One absolutely positioned face per font. Every 3600 ms the current face gets `.out` and the next loses it; `.face` transitions opacity, filter, transform and letter-spacing over 1.1 s; `.out` = `opacity:0; filter:blur(10px); transform:scale(.96); letter-spacing:.06em`.
- Only fonts that load are used: `(await document.fonts.load('66px "<family>"')).length > 0` (catch rejections). Fewer than 2 loaded → no cycling, first available face (or the fallback) stays.
- Pancake morph on the same beat over 1.1 s with cubic ease-in-out between circle → heart → star → flower → circle. Each outline is sampled densely, then resampled to N = 160 points by arc length starting at the top, and interpolated point by point:
  - circle `(sin t, −cos t)`; heart `x = 16 sin³t / 17`, `y = −(13 cos t − 5 cos 2t − 2 cos 3t − cos 4t)/17 + 0.12`; star: 10 vertices alternating radius 1.08 / 0.48 from the top, `y + 0.06`; flower `r = 0.8 + 0.2 cos 6t`.
- Marquee: copy the `#team` items twice into a `.track` (text via `textContent`, prefixed "Team"), CSS `translateX(0 → -50%)` over 16 s linear, infinite.
- `prefers-reduced-motion: reduce` → no cycling, no morph, no marquee animation.
- Pause the timer while Home is hidden (`pb:page`).

- [ ] **Step 4: Verify**

Test → PASS. Browser on `/`: a different face is visible after 4 s and `#homePan` path `d` changes; buttons open About/Sim/Design; names scroll inside the left strip only; with `prefers-reduced-motion` emulated nothing moves; with `fonts.googleapis.com` and `fonts.gstatic.com` blocked (Playwright route abort) there are no console errors and the title stays still.

- [ ] **Step 5: Commit** — `git add pancakebot/hmi/static/home.js && git commit -am "Home page: morphing title and pancake, team marquee"`.

---

### Task 4: Sim page — layout, simplification, Results, fullscreen

Rebuild `#page-sim` as in the spec's Sim section: header + machine bar; row 1 Robot card (≈1.5) and Design card (1); row 2 Camera check, Iterative learning, Results.

**Files:**
- Modify: `static/index.html` (`#page-sim`), `static/app.js`, `static/motion.js` (`Combined`, `bindToolbar`, new `bindFullscreen`), `static/style.css`
- Test: `tests/test_hmi.py`

**Interfaces:**
- Consumes: `/api/learning` `trials` (Task 1); pages (Task 2).
- Produces: `bindFullscreen(stage: HTMLElement): void` in `motion.js` (button `.t-fs` inside the stage); `renderResults(trials: {score, line_err_mm, width_err}[]): void` in `app.js`, exposed as `window.pancake.renderResults`; Results container `#results`; menu `#moreBtn` / `#moreMenu`.

Kept IDs (behaviour unchanged): `#designTabs` and its panes, `#prompt #interpret #intentNote .tline #shapeGrid #iconList #file #logoFill #logoInvert #logoRemove #logoThumb #drawCanvas #drawUndo #drawClear #startOver #size #sizeVal #pshape #preview #stats #warnings #mode #make #mkind #port #portList #connect #calibrate #gcode #clearGriddle #resetLearn #imgTabs #camImg #imgNote #charts #trainCls #trainN #train #c-stage #c-hud #c-play #c-timeline #c-time #c-speed #c-t-path #c-t-ghost #c-steps #c-now #c-flow`.
Removed IDs (delete the DOM and the JS that touches them): `#mirror` (preview is never mirrored), `#plantNote` (its text becomes the `title` of `#mkind`), `#calNote` (calibrated state shows as "Calibrate camera ✓"), `#events`, `#result`, `#thetaTable`, `#c-title #c-src #c-stamp #c-mode #c-make #c-plan #c-train #c-auto #c-img #c-imgNote #c-result #c-charts #c-fit`, the legend, and the Combined Labels button.

- [ ] **Step 1: Write the failing test**

```python
def test_sim_page(client):
    html = client.get("/").text
    for i in ("c-stage", "preview", "make", "moreMenu", "results", "camImg", "charts"):
        assert f'id="{i}"' in html, i
    for i in ("c-make", "c-fit", "c-img", "thetaTable", "events", "mirror", "plantNote", "view-learn", "view-combined"):
        assert f'id="{i}"' not in html, i
    assert html.count('class="t-fs"') >= 1
```

- [ ] **Step 2: Run it to verify it fails** → FAIL.

- [ ] **Step 3: Implement the page**

- Machine bar (pill): `#mkind` (Simulation / Robot (Arduino over USB, webcam) / Hardware-in-the-loop), `#port` + `#portList` hidden while Simulation, `#connect`, `#moreBtn` "⋯" opening `#moreMenu` (`#calibrate`, `#gcode` "Download G-code", `#clearGriddle`, `#resetLearn` "Reset learning…"); click outside closes it. Keep the `Hardware_switch` handlers.
- Robot card: `#c-stage` with toolbar Front-left, Pan close-up, Front, Side, Top, Toolpath, See-through, `.t-fs` top-right, `#c-hud`; player; `#c-steps` as a row of compact cards (`li.done` ✓, `li.now` highlighted in gold); `#c-now` as a three-column grid; flow strip `#c-flow` ≈80 px with the legend and one-line caption.
- `Combined`: `new Viewer(this.stage, [])` (no labels); `bindToolbar` skips a missing `.t-labels`; always auto-play a new run; delete the code for the removed IDs (`setData`, `loadPlan`, `show`, `onStatus`, `renderResult`, `drawCharts`, `fitCheck`, `bindUI`), keeping the `PB.refreshLearning()` call when a new `motion_id` arrives.
- `bindFullscreen(stage)`: hide `.t-fs` when `!document.fullscreenEnabled`; click toggles `stage.requestFullscreen()` / `document.exitFullscreen()`; on `fullscreenchange` show ⤡ / ⤢ and set `aria-pressed`. CSS `.stage:fullscreen { aspect-ratio: auto; width: 100vw; height: 100vh; border-radius: 0 }`. Call it for `#c-stage`.
- Design card: header "Design" with a small `#startOver` link; segmented `#designTabs`; `#preview` centred at ≈270 px; `#stats` as one row (pour time, batter, art class, size; refill warning stays); `#warnings`; row `#pshape` + `#size`; row `#mode` + `#make` (one Make it! for the page).
- Camera check: `#imgTabs` buttons `overlay` "Target vs actual" (default `imgTab`), `live` "Camera", `served` "Served (sim)"; `#camImg`, `#imgNote`; caption "green = planned · red = where the batter landed".
- Iterative learning: `#charts` via `drawCharts(box, d, true)`; row `#trainCls`, `#trainN`, `#train`.
- Results `#results`, four tiles via `renderResults(d.trials || [])` from `refreshLearning()`:
  - use entries with `line_err_mm != null`; `last5` = the last 5, `first5` = the first 5;
  - **Accuracy** = mean line error of `last5` (mm, 2 decimals under 1 mm, else 1), "average line error";
  - **Precision** = "±" + sample standard deviation (n − 1) of `last5` line errors, "spread between pancakes"; "–" with fewer than 2;
  - **Line width** = mean `width_err` × 100 of `last5`, rounded, "% off target";
  - **Score** = latest score, rounded, "out of 100";
  - more than 5 entries: under Accuracy and Precision, "▼ from X" (ok colour) when lower than `first5`'s value, "▲ from X" (muted) when higher;
  - no entries: every value "–" and the caption "No pancakes yet".
- `poll()`: stop touching removed IDs; disable `#make #train #clearGriddle #calibrate #connect` while busy.

- [ ] **Step 4: Verify**

Test → PASS; full suite → all pass. Browser on `#sim`: typing text updates the large preview and the 3D view replans (HUD shows "Layer 1 of …"); Make it! runs and the replay plays by itself, the camera image switches to Target vs actual, and Results fill in; `window.pancake.renderResults([{score: 80, line_err_mm: null, width_err: null}])` shows "–" everywhere (no `NaN`); ⋯ menu opens and closes; choosing Robot shows the port box; ⤢ makes the stage fill the screen and Esc restores it; no console errors.

- [ ] **Step 5: Commit** — `git commit -am "Sim page: one design-and-replay page with Results and fullscreen"`.

---

### Task 5: Tab lock, lock strip, STOP and messages

**Files:**
- Modify: `static/index.html` (lock strip and `#toast` under the banner; remove `#estop`), `static/app.js`, `static/style.css`
- Test: `tests/test_hmi.py`

**Interfaces:**
- Consumes: `showPage`, `poll()` status (`busy`, `events`, `error`).
- Produces: `#lockStrip` (`#lockText`, `#lockBar`, `#stop`), `#toast`; `jobLabel(events: object[]): {text: string, frac: number | null}`; `showToast(msg: string, kind?: "err" | "warn")` exposed on `window.pancake`.

- [ ] **Step 1: Write the failing test**

```python
def test_lock_strip_served(client):
    html = client.get("/").text
    assert all(f'id="{i}"' in html for i in ("lockStrip", "lockText", "lockBar", "stop", "toast"))
    assert 'id="estop"' not in html
```

- [ ] **Step 2: Run it to verify it fails** → FAIL.

- [ ] **Step 3: Implement**

- `jobLabel`: walk `events` back to the newest `start` / `train_start` / `calibrating`: `start` → `Making “<title>”`, `frac` = (latest `drawing.layer` + 1) / `planned.layers`; `train_start` → `Training <trials> <cls> pancake(s)`, `frac` = `train` events since it / `trials`; `calibrating` → "Calibrating camera", `null`; otherwise "Working…". Titles go through `esc()`.
- Lock strip (shown only while busy): `#lockText` + "tabs unlock when it's done", progress `#lockBar` (hidden when `frac` is null), red pill **STOP** `#stop` → `api("/api/stop", {})`.
- Lock: while busy, banner tabs other than Sim are `disabled`; `showPage(x)` with `x !== "sim"` goes to Sim instead (covers `hashchange`, `data-go`, and reload, because the first poll applies the lock); when busy turns on while another page is shown, switch to Sim. Unlock when busy turns off.
- `#toast` under the banner, dismissible (✕), auto-hides after 8 s for warnings: shown when `status.error` changes to a new non-null value (kind `err`) and for each new `warning` or `pan` event with a message (kind `warn`); text via `esc()`.

- [ ] **Step 4: Verify**

Test → PASS. Browser: Make it! on `#sim` → strip shows "Making “…”" with progress, other tabs are disabled, `location.hash = "#about"` snaps back to `#sim`, a reload mid-job lands on `#sim` locked; STOP ends the job and everything unlocks; a Playwright route that answers one `/api/status` with `"error": "test failure"` shows the error toast, and ✕ dismisses it; no console errors.

- [ ] **Step 5: Commit** — `git commit -am "Lock the tabs while the robot works; STOP and messages under the banner"`.

---

### Task 6: Design page — today's robot

**Files:**
- Modify: `static/index.html` (`#page-design`), `static/motion.js` (`GROUPS`, `PARTS`, labels, `initMechanics`, `Viewer.updateLabels`), `static/style.css`
- Test: `tests/test_hmi.py`

**Interfaces:**
- Consumes: `buildRevG5()`, `L3`, `toThree`, `CARRIAGE`, `NOZZLE_OFF`, `TIP_Z`, `OLD_XCAR` (existing in `motion.js`); `bindFullscreen` (Task 4).
- Produces: group name `"Batter carriage"` (replaces `"X carriage + Z"` everywhere, including `updateLabels`).

- [ ] **Step 1: Write the failing test**

```python
def test_design_page(client):
    html = client.get("/").text
    assert 'id="m-stage"' in html and 'id="m-groups"' in html and 'id="m-parts"' in html
    assert "Mismatches and open items" not in html and "In the project folder" not in html
```

- [ ] **Step 2: Run it to verify it fails** → FAIL.

- [ ] **Step 3: Implement**

- Markup: header "Design" + "The whole robot in 3D. Drag to orbit, scroll to zoom, and slide the axes to see how it moves."; grid ≈2.1 : 1. Left card: `#m-stage` (toolbar Front-left, Rear-right, Front, Side, Top, Labels on, `.t-fs`), sliders `#m-sy` / `#m-sx` with outputs side by side. Right rail cards: Show (`#m-groups`), Parts (`#m-parts`, max-height with scroll), Key numbers (mm): Frame outside 378.8 × 430.8 · Clear travel (Y × X) ≈ 290 × 225 · Rail tops above table 304 (244–364) · Nozzle above pan 60, fixed · Belts GT2, Y ≈ 1000 × 2, X ≈ 810. Remove the issues, files, "As modelled" and stamp blocks.
- `initMechanics`: after `load()`, hide `OLD_XCAR` nodes; add `car = buildRevG5()` to the scene and place it at `toThree([CARRIAGE[0] + dx, CARRIAGE[1] + dy, 0])` in `move()`; frame the iso preset so the bottle top is in view (Combined uses `{y: -10, dist: 1450}`). "Batter carriage" toggles `car.visible`.
- Labels: tab 2's `LABELS` without "X carriage", "Z motor", "Z spool", plus function labels with mode `"x"` (hidden with the group) at carriage-local points: "Rev G5 X carriage" `(37, -40, 118)`, "Bottle" `(0, 33, 205)`, "Pump (Rev J)" `(-36, -54, -1)`, "Nozzle (fixed, no Z)" `(NOZZLE_OFF[0], NOZZLE_OFF[1], TIP_Z + 4)`, each `() => car ? car.localToWorld(L3(...)) : null`.
- `PARTS`: drop the `x_carriage`, `z_motor`, `z_spool` rows; append fixed-colour rows "Rev G5 batter carriage" `#c98d2e`, "Peristaltic pump (Rev J)" `#2f5d9c`, "Batter bottle" `#dfe9f3` (qty 1).

- [ ] **Step 4: Verify**

Test → PASS. Browser on `#design`: the Rev G5 carriage, bottle and pump show with labels and no Z spool/motor; both sliders move the carriage with the gantry; "Batter carriage" off hides it and its labels; Labels toggles all labels; ⤢ works; no console errors.

- [ ] **Step 5: Commit** — `git commit -am "Design page: today's robot with the Rev G5 carriage"`.

---

### Task 7: About page

**Files:**
- Create: `static/img/robot.png` (render of the Design page's iso view, labels off, ≈1200 px wide)
- Modify: `static/index.html` (`#page-about`), `static/style.css`
- Test: `tests/test_hmi.py`

- [ ] **Step 1: Write the failing test**

```python
def test_about_page(client):
    html = client.get("/").text
    assert "How it works" in html and "Using the simulation" in html and "/static/img/robot.png" in html
    r = client.get("/static/img/robot.png")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"
```

- [ ] **Step 2: Run it to verify it fails** → FAIL.

- [ ] **Step 3: Implement** (copy approved in the mockup review)

- Make `robot.png` with Playwright: open `#design`, turn Labels off, Front-left view, screenshot `#m-stage`; keep it under ~400 KB.
- Hero: heading "A robot that decorates pancakes"; "Pancake Decorator pipes batter onto a hot pan to draw words, shapes, logos or your own sketch, then cooks the base over it. A camera checks every pancake, and the robot learns from each one, so the next comes out closer to the design."; muted "Our ME 416 final project. Pancakes first; the same idea works for decorating other confections."; the image beside it.
- "How it works", four numbered cards: **Design** "Describe it in words, type text, pick shapes, upload a logo or draw." · **Plan** "The design becomes toolpaths: dark details first, the base last." · **Pour** "The gantry moves a fixed nozzle while a pump pushes batter from the bottle." · **Check & learn** "The camera compares the pancake to the design and corrects the next one."
- "Using the simulation", ordered list: 1 "Open **Sim**. It runs on a simulated robot unless a real one is connected." 2 "Make a design in the **Design** panel. The preview shows what will be poured." 3 "Press **Make it!** and watch the robot pour it in 3D. Other tabs lock until it's done; **STOP** halts it at any time." 4 "Check **Camera check** and **Results** to see how close it came." 5 "Press **Train** to make several pancakes in a row and watch accuracy and precision improve."
- Card "Want to see the hardware?": "The **Design** tab has the full robot in 3D, with every part labelled and both axes you can slide." (Design is a `data-go="design"` link) and chips: Arduino Uno + CNC Shield · GRBL 1.1 · USB webcam · Peristaltic pump · ≈ 290 × 225 mm travel · 80–200 mm pancakes.

- [ ] **Step 4: Verify** — test → PASS; browser `#about` matches the mockup, the Design link works, no console errors.

- [ ] **Step 5: Commit** — `git add pancakebot/hmi/static/img/robot.png && git commit -am "About page"`.

---

### Task 8: Docs and final check

**Files:**
- Modify: `README.md` (the "page has three tabs" section, line ~50, and the "(tab 2)" mention, line ~99)

- [ ] **Step 1: Update the README** — replace the three-tab list with the four pages (`#home`, `#about`, `#sim`, `#design`; old hashes still work), one line each; "(tab 2)" → "(the Design page)". Mention that team names are edited in `pancakebot/hmi/static/index.html` (`<ul id="team">`).
- [ ] **Step 2: Full test run** — `.venv/bin/python -m pytest -q` → all pass (99 + 9 new).
- [ ] **Step 3: Browser pass** — every page at 1440 × 900 and 1024 × 768 (columns stack, nothing overlaps), Review Focus items 1–5, no console errors on any page.
- [ ] **Step 4: Commit** — `git commit -am "README: the four HMI pages"`.
