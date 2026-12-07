// Pancake Bot HMI: the two 3D views.
//   Design page          the CAD prototype of the X/Y/Z gantry (30 Nov 2026), moved by hand. Its dimensions
//                        are the true ones: config/machine.json takes its travel, pan and park from it.
//   Sim page             the same model driven by a real job: the gantry follows the simulated G-code,
//                        carrying the batter carriage (pump, bottle, fixed nozzle; the ME team's assembly,
//                        x_carriage.glb), batter appears where the simulated dispenser put it, the camera
//                        photographs each layer and the learner scores the pancake.
// Loaded as an ES module after app.js, which provides window.pancake (shared state and helpers).
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";

const PB = window.pancake;
const $ = (s, e = document) => e.querySelector(s);
const $$ = (s, e = document) => [...e.querySelectorAll(s)];
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const MODEL_URL = "/static/models/prototype_nov30.glb";
const CARRIAGE_URL = "/static/models/x_carriage.glb";    // batter carriage, from scripts/carriage_model.py

// ------------------------------------------------------------ CAD facts (prototype, 30 Nov 2026)
// CAD machine coordinates in mm: x to the right, y toward the back, z up, rail tops at z = 0.
const X = 378.8, Y = 430.8, H = 12.7, R = 25.4, YB = 215, ZB = 40.4, ZYB = 20.75, ZXB = 75,
      ZFLOOR = -296.5, GROUND = -304, YM = Y + 33.42, XR = X - H, XL = H;
// Clear travel in mm from the middle, in 5 mm steps: Y from the prototype's collision check, X from
// scripts/carriage_model.py --travel (the batter carriage's V-wheels reach the Y carriages).
const TRAVEL = {x: [-85, 90], y: [-145, 145]};
// X carriage centre with both axes in the middle (on the X beam's centreline).
const CARRIAGE = [189.15, 214.9];
// The batter carriage (ME team's assembly, 3 Dec 2026: docs/x_carriage/README.md) replaces the CAD's X carriage
// and Z spool. No Z axis: the nozzle, a Ø6.35 steel tube, is fixed with its tip 247 mm under the beam's centre.
const TIP_Z = ZB - 247;                    // nozzle tip, 207 mm under the rail tops
const NOZZLE_OFF = [-7, -36.3];            // nozzle relative to the carriage centre (x, y)
const BOTTLE_FULL = 120;                   // the batter's highest level in the bottle, mm
// G-code (0, 0): the nozzle with both axes at their front-left stops (home). config/machine.json
// uses the same frame: workspace_mm = the clear travel, pancake_center_mm = the nozzle with both
// axes in the middle.
const HOME = [CARRIAGE[0] + TRAVEL.x[0] + NOZZLE_OFF[0], CARRIAGE[1] + TRAVEL.y[0] + NOZZLE_OFF[1]];
const CAD_PAN = {rim: 254, wall: 40};      // the CAD's reference pan: 10", centred under the frame, on the table
const PAN_FLOOR = GROUND + 3;              // its cooking surface (the Sim page raises the pan to the nozzle instead)
const OLD_XCAR = ["x_carriage", "z_motor", "z_shaft", "z_spool"];   // CAD parts the batter carriage replaces (hidden on both pages)

const GANTRY = ["y_carriage_left", "y_carriage_right", "x_beam", "x_motor", "x_shaft", "x_pulleys", "x_belt", "x_carriage", "z_motor", "z_shaft", "z_spool"];
const XCAR = ["x_carriage", "z_motor", "z_shaft", "z_spool"];
const GROUPS = {
  "Frame": ["rails", "posts", "gussets", "brackets"],
  "Legs": ["leg_tubes", "leg_pins", "leg_pads"],
  "Y drive": ["y_motor_holders", "caps", "y_motors", "y_shafts", "y_pulleys"],
  "Belts": ["y_belts", "x_belt"],
  "Gantry": ["y_carriage_left", "y_carriage_right", "x_beam", "x_motor", "x_shaft", "x_pulleys"],
  "Batter carriage": [],                  // its own model, not a CAD part (initMechanics toggles it)
  "Pan": ["pan_reference"],
};
const PARTS = [
  ["rails", "Aluminium rails (380 Y, 328 front/back)", "4"], ["posts", "Posts, cut to 236.5 mm, 10 × Ø5 holes", "4"],
  ["gussets", "Corner gussets (PLA)", "8"], ["brackets", "Inside corner brackets (PLA)", "4"],
  ["leg_tubes", "Leg tubes, 181 mm (PETG)", "4"], ["leg_pins", "Leg pins (PETG)", "4"], ["leg_pads", "Foot pads (TPU)", "4"],
  ["y_motor_holders", "Y motor holders, 39 mm", "2"], ["y_motors", "Y motors, NEMA 17 17HS15-1504S-X1", "2"],
  ["caps", "Caps with 3693N13 idlers (front posts)", "2"], ["y_pulleys", "GT2 20T drive pulleys / idlers", "—"],
  ["y_belts", "GT2 belts", "3"], ["y_carriage_left", "Left Y carriage (mkIV) + X motor", "1"],
  ["y_carriage_right", "Right Y carriage (Mirror mkIII) + X idler", "1"], ["x_beam", "X beam, 316 mm rail", "1"],
  ["pan_reference", "10 in pan, reference only", "—"],
  // the batter carriage (x_carriage.glb), in its colours (scripts/carriage_model.py)
  [null, "X carriage: slider, wheel bars, 4 V-wheels Ø24", "1", "#b8342c"], [null, "Hanger: front, rear upper, rear lower", "1", "#2f5d9c"],
  [null, "Peristaltic pump: GT2 rotor, 2 × 608 rollers", "1", "#3c4550"], [null, "Pump motor, NEMA 17", "1", "#1d1e21"],
  [null, "Bottle 60 × 50 × 125 (≤ 145 mL) + holder", "1", "#c98d2e"], [null, "Nozzle: Ø6.35 steel tube, 48 mm", "1", "#8d99a6"],
];
// labels: [text, [x,y,z] in CAD coords or a function giving a world point, moves with: s(tatic) / g(antry) / x (carriage)]
const LABELS = [
  ["Side rail 380 (×2)", [XL, 110, 0], "s"],
  ["Front rail 328", [250, H, 0], "s"],
  ["Post 236.5, flush top (×4)", [X - H, -0.3, -95], "s"],
  ["Corner gusset (×8)", [X - R - 18, 0, -R - 14], "s"],
  ["Inside corner bracket (×4)", [R + 30, R + 4, 0.3], "s"],
  ["PETG leg tube 181 (×4)", [H, H - 19, ZFLOOR + 140], "s"],
  ["Leg pin (post 25 / tube 85)", [X - H + 19, H + 20, ZFLOOR + 85], "s"],
  ["TPU foot pad", [H, H - 16.4, GROUND + 0.8], "s"],
  ["Y motor holder 39 mm (×2)", [XR - 25.8, Y + 40, -20], "s"],
  ["Y motor NEMA 17 (×2)", [XL, YM + 21.6, -25], "s"],
  ["Cap + 3693N13 idler (×2)", [XR, H, 29], "s"],
  ["Y belt ≈1000 (×2)", [XR + 6.4, 330, ZYB + 3], "s"],
  ["Left Y carriage + X motor", [XL - 10, YB + 20, 62], "g"],
  ["Right Y carriage + X idler", [XR + 8, YB - 10, 62], "g"],
  ["X beam 316", [95, YB - 12.7, ZB], "g"],
  ["X belt ≈810", [285, YB - 6.4, ZXB + 3], "g"],
  ["10 in pan (reference)", [X / 2, Y / 2 - 127, GROUND + 40], "s"],
];
const toThree = ([x, y, z]) => new THREE.Vector3(x - X / 2, z, -(y - Y / 2));
const VIEWS = {iso: [-1, 0.62, 1.05], rear: [1, 0.62, -1.05], front: [0, 0.12, 1], side: [1, 0.12, 0],
               top: [0.0001, 1, 0.0001], pan: [0, 1, 1.1]};

let modelBuf = null;                     // fetched once, parsed separately by each page
const modelBuffer = () => modelBuf ||= fetch(MODEL_URL).then(r => {
  if (!r.ok) throw new Error(`model: HTTP ${r.status}`);
  return r.arrayBuffer();
}).catch(e => { modelBuf = null; throw e; });

// ------------------------------------------------------------ shared 3D viewer
class Viewer {
  constructor(stage, labels) {
    this.stage = stage;
    this.loading = $(".loading", stage);
    const r = this.renderer = new THREE.WebGLRenderer({canvas: $("canvas", stage), antialias: true});
    r.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    r.outputColorSpace = THREE.SRGBColorSpace;
    const scene = this.scene = new THREE.Scene();
    this.cam = new THREE.PerspectiveCamera(30, 1, 5, 8000);
    this.controls = new OrbitControls(this.cam, r.domElement);
    this.controls.enableDamping = true;
    scene.add(new THREE.HemisphereLight(0xffffff, 0x8a8f96, 1.6));
    const d1 = new THREE.DirectionalLight(0xffffff, 1.6); d1.position.set(-500, 900, 700); scene.add(d1);
    const d2 = new THREE.DirectionalLight(0xffffff, 0.6); d2.position.set(600, 300, -600); scene.add(d2);
    const ground = new THREE.Mesh(new THREE.CircleGeometry(400, 96),
      new THREE.MeshStandardMaterial({color: 0x8d969c, transparent: true, opacity: 0.18}));
    ground.rotation.x = -Math.PI / 2; ground.position.y = GROUND - 0.5; scene.add(ground);
    this.nodes = {}; this.base = {}; this.dx = 0; this.dy = 0; this.groupOn = {};
    this.showLabels = true; this.panTarget = new THREE.Vector3(0, PAN_FLOOR, 0);
    this.frame = {y: -110, dist: 1150};                // what the preset views look at, and from how far
    const box = $(".labels", stage);
    this.labs = labels.map(([text, p, m]) => {
      const el = document.createElement("div"); el.className = "lab hide"; el.innerHTML = "<span></span><i></i><b></b>";
      el.querySelector("span").textContent = text; box.appendChild(el);
      return {el, p: typeof p === "function" ? p : toThree(p), m};
    });
    this.v = new THREE.Vector3(); this.rc = new THREE.Raycaster(); this.occl = new Map(); this.frameNo = 0;
    this.running = false; this.onFrame = null;
    new ResizeObserver(() => this.size()).observe(stage); this.size();
    this.readBg();
    matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => this.readBg());
    this.setView("iso");
  }
  readBg() { this.scene.background = new THREE.Color(PB.css("--stage") || "#e6e7e4"); }
  size() {
    const w = this.stage.clientWidth, h = this.stage.clientHeight;
    if (!w || !h) return;                               // page hidden
    this.renderer.setSize(w, h, false); this.cam.aspect = w / h; this.cam.updateProjectionMatrix();
  }
  setView(v) {
    const d = new THREE.Vector3(...VIEWS[v]).normalize();
    if (v === "pan") this.controls.target.copy(this.panTarget);
    else this.controls.target.set(0, v === "top" ? 0 : this.frame.y, 0);
    this.cam.position.copy(this.controls.target).addScaledVector(d, v === "pan" ? 640 : this.frame.dist);
    this.controls.update();
  }
  async load() {
    try {
      const buf = await modelBuffer();
      const gltf = await new Promise((res, rej) => new GLTFLoader().parse(buf, "", res, rej));
      const root = this.root = gltf.scene;
      root.position.set(-X / 2, 0, Y / 2); this.scene.add(root);
      root.traverse(o => {
        if (!o.isMesh) return;
        o.material.side = THREE.DoubleSide;
        if (o.name.includes("pan") || o.parent?.name.includes("pan")) { o.material.transparent = true; o.material.opacity = 0.35; }
      });
      root.children.forEach(n => { this.nodes[n.name] = n; this.base[n.name] = n.position.clone(); });
      root.traverse(o => {                              // names may sit on child meshes
        if (o.name && !this.nodes[o.name] && PARTS.some(p => p[0] === o.name)) { this.nodes[o.name] = o; this.base[o.name] = o.position.clone(); }
      });
      this.loading.hidden = true;
      this.applyGantry();
    } catch (e) {
      console.error(e);
      this.loading.textContent = "The 3D model did not load. Reload the page to try again.";
      throw e;
    }
  }
  setGantry(dy, dx) { if (dy !== this.dy || dx !== this.dx) { this.dy = dy; this.dx = dx; this.applyGantry(); } }
  applyGantry() {
    for (const k of GANTRY) {
      const n = this.nodes[k]; if (!n) continue;
      n.position.copy(this.base[k]); n.position.z -= this.dy;
      if (XCAR.includes(k)) n.position.x += this.dx;
    }
  }
  setGroup(g, on) { this.groupOn[g] = on; for (const k of GROUPS[g]) if (this.nodes[k]) this.nodes[k].visible = on; }
  start() {
    if (this.running) return;
    this.running = true; this.size();
    let last = performance.now();
    const loop = now => {
      if (!this.running) return;
      const dt = Math.min((now - last) / 1000, 0.1); last = now;
      this.frameNo++;
      this.onFrame?.(dt);
      this.controls.update(); this.renderer.render(this.scene, this.cam);
      this.updateLabels();
      requestAnimationFrame(loop);
    };
    requestAnimationFrame(loop);
  }
  stop() { this.running = false; }
  occluded(L, pt) {                                     // raycast against the CAD parts, every 8th frame
    if (!this.root) return false;
    if (this.frameNo % 8 !== 0 && this.occl.has(L)) return this.occl.get(L);
    const dir = pt.clone().sub(this.cam.position), d = dir.length();
    this.rc.set(this.cam.position, dir.normalize()); this.rc.far = d - 4;
    const hit = this.rc.intersectObject(this.root, true).some(h => h.object.visible && h.object.parent?.visible !== false && !h.object.material?.transparent);
    this.occl.set(L, hit); return hit;
  }
  updateLabels() {
    const w = this.stage.clientWidth, h = this.stage.clientHeight, v = this.v, shown = [];
    for (const L of this.labs) {
      if (!this.showLabels) { L.el.classList.add("hide"); continue; }
      if (typeof L.p === "function") {
        const p = L.p(); if (!p) { L.el.classList.add("hide"); continue; }
        v.copy(p);
      } else {
        v.copy(L.p); if (L.m !== "s" && L.m !== "n") v.z -= this.dy; if (L.m === "x") v.x += this.dx;
      }
      const world = v.clone();
      const g = L.m === "x" ? "Batter carriage" : L.m === "g" ? "Gantry" : null;
      v.project(this.cam);
      const vis = v.z < 1 && Math.abs(v.x) < 1.05 && Math.abs(v.y) < 1.05 && (!g || this.groupOn[g] !== false) && !this.occluded(L, world);
      L.el.classList.toggle("hide", !vis);
      if (vis) {
        L.x = (v.x + 1) / 2 * w; L.y = (1 - v.y) / 2 * h;
        L.el.style.left = L.x + "px"; L.el.style.top = L.y + "px"; shown.push(L);
      }
    }
    this.unstack(shown);
  }
  // Labels whose boxes would overlap: the one anchored lower keeps the short leader, the other's leader
  // grows until its box clears every box below it.
  unstack(shown) {
    const LEAD = 16, DOT = 3, placed = [];
    for (const L of shown.sort((a, b) => b.y - a.y)) {
      if (!L.w) { const s = L.el.firstChild; L.w = s.offsetWidth + 6; L.h = s.offsetHeight + 2; }
      let lead = LEAD;
      for (let moved = true; moved && lead < 200;) {
        moved = false;
        const bottom = L.y - DOT - lead;
        for (const P of placed)
          if (Math.abs(P.x - L.x) < (P.w + L.w) / 2 && bottom > P.top && bottom - L.h < P.bottom) {
            lead = L.y - DOT - P.top; moved = true;
          }
      }
      placed.push({x: L.x, w: L.w, top: L.y - DOT - lead - L.h, bottom: L.y - DOT - lead});
      if (L.lead !== lead) { L.lead = lead; L.el.children[1].style.height = lead + "px"; }
    }
  }
}

function bindToolbar(root, viewer) {
  const cams = $$("[data-cam]", root);
  cams.forEach(b => b.addEventListener("click", () => {
    viewer.setView(b.dataset.cam);
    cams.forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  }));
  const tl = $(".t-labels", root);                   // the Sim view has no labels
  tl?.addEventListener("click", () => { viewer.showLabels = !viewer.showLabels; tl.setAttribute("aria-pressed", String(viewer.showLabels)); });
}

// ⤢ button: the 3D view fills the screen (Esc or ⤡ to leave); the viewer resizes itself.
function bindFullscreen(stage) {
  const b = $(".t-fs", stage);
  if (!b) return;
  if (!document.fullscreenEnabled) { b.hidden = true; return; }
  b.addEventListener("click", () => document.fullscreenElement === stage ? document.exitFullscreen() : stage.requestFullscreen().catch(() => {}));
  document.addEventListener("fullscreenchange", () => {
    const on = document.fullscreenElement === stage;
    b.textContent = on ? "⤡" : "⤢"; b.setAttribute("aria-pressed", String(on)); b.title = on ? "Leave full screen" : "Full screen";
  });
}

function webglFailed(stage, e) {
  console.error(e);
  $(".loading", stage).textContent = "3D needs WebGL, which this browser has turned off.";
}

// ------------------------------------------------------------ page 2: mechanical motion (the prototype)
function initMechanics() {
  const root = $("#view-motion"), stage = $("#m-stage");
  const car = buildCarriage(() => fillBottle(car));         // replaces the CAD's X carriage + Z
  const onCar = (x, y, z) => () => car.visible ? car.localToWorld(L3(x, y, z)) : null;
  const labels = [...LABELS,
    ["X carriage, 4 V-wheels", onCar(46, -30, ZB + 30), "x"], ["Bottle ≤ 145 mL", onCar(30, 66, ZB - 100), "x"],
    ["Peristaltic pump + NEMA 17", onCar(-42.5, -57.2, ZB - 125), "x"], ["Nozzle (fixed, no Z)", onCar(NOZZLE_OFF[0], NOZZLE_OFF[1], TIP_Z + 4), "x"]];
  let viewer;
  try { viewer = new Viewer(stage, labels); } catch (e) { webglFailed(stage, e); return null; }
  viewer.frame = {y: -90, dist: 1450};                       // fit the frame and the carriage hanging under it
  viewer.setView("iso");
  viewer.scene.add(car);
  bindToolbar(root, viewer);
  bindFullscreen(stage);
  const out = (dv, axis) => `${dv > 0 ? "+" : ""}${dv} mm from middle ${dv < 0 ? `(toward ${axis[0]})` : dv > 0 ? `(toward ${axis[1]})` : ""}`;
  const move = () => {
    const dy = +$("#m-sy").value, dx = +$("#m-sx").value;
    viewer.setGantry(dy, dx);
    car.position.copy(toThree([CARRIAGE[0] + dx, CARRIAGE[1] + dy, 0]));
    $("#m-oy").textContent = out(dy, ["front", "back"]);
    $("#m-ox").textContent = out(dx, ["left", "right"]);
  };
  $("#m-sy").addEventListener("input", move); $("#m-sx").addEventListener("input", move);
  for (const [g] of Object.entries(GROUPS)) {
    const b = document.createElement("button"); b.textContent = g; b.setAttribute("aria-pressed", "true");
    b.addEventListener("click", () => {
      const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", String(on)); viewer.setGroup(g, on);
      if (g === "Batter carriage") car.visible = on;
    });
    $("#m-groups").appendChild(b);
  }
  move();
  viewer.load().then(() => {
    for (const k of OLD_XCAR) if (viewer.nodes[k]) viewer.nodes[k].visible = false;
    move();
    const ul = $("#m-parts");
    for (const [k, txt, q, fixed] of PARTS) {
      let col = fixed || "#888"; if (k) viewer.nodes[k]?.traverse(o => { if (o.isMesh) col = "#" + o.material.color.getHexString(THREE.SRGBColorSpace); });
      const li = document.createElement("li"); li.innerHTML = `<span class="sw"></span><span></span><span class="qty"></span>`;
      li.children[0].style.background = col; li.children[1].textContent = txt; li.children[2].textContent = q; ul.appendChild(li);
    }
  }).catch(() => {});
  return {viewer, show() { viewer.start(); }, hide() { viewer.stop(); }};
}

// ------------------------------------------------------------ page 3: combined
const upper = (a, v) => { let lo = 0, hi = a.length; while (lo < hi) { const m = (lo + hi) >> 1; if (a[m] <= v) lo = m + 1; else hi = m; } return lo; };
const fmtTime = s => { s = Math.max(0, Math.round(s)); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
const signed = (v, d = 0) => `${v > 0 ? "+" : v < 0 ? "−" : ""}${Math.abs(v).toFixed(d)}`;
const SHADE_VAR = {dark: "--dark", medium: "--medium", light: "--light"};
const shadeCss = s => PB.css(SHADE_VAR[s] || "--light");

const BATTER_VS = `varying vec2 vUv;
void main() { vUv = uv; gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0); }`;
// The batter map (hmi/motion.py): R,G = time batter first landed here (T_STEP units), B = layer + 1.
const BATTER_FS = `uniform sampler2D map; uniform float now; uniform float tstep; uniform vec3 cols[8];
varying vec2 vUv;
void main() {
  vec4 c = texture2D(map, vUv);
  float layer = floor(c.b * 255.0 + 0.5);
  if (layer < 0.5) discard;
  float t = (floor(c.r * 255.0 + 0.5) * 256.0 + floor(c.g * 255.0 + 0.5)) * tstep;
  if (t > now) discard;
  vec3 col = cols[7];
  for (int i = 0; i < 8; i++) if (abs(float(i + 1) - layer) < 0.5) col = cols[i];
  float fresh = clamp(1.0 - (now - t) / 1.5, 0.0, 1.0);      // wet, just-piped batter is paler
  gl_FragColor = vec4(mix(col, vec3(1.0, 0.97, 0.88), 0.45 * fresh), 1.0);
  #include <colorspace_fragment>
}`;

// ------------------------------------------------------------ batter carriage (the ME team's assembly)
// x_carriage.glb has its origin on the X beam's centreline. It hangs in a group whose local frame is CAD mm
// (x along the beam, y toward the back, z up, rail tops = 0), so the group moves like the old X carriage.
const L3 = (x, y, z) => new THREE.Vector3(x, z, -y);
let carBuf = null;
const carriageBuffer = () => carBuf ||= fetch(CARRIAGE_URL).then(r => {
  if (!r.ok) throw new Error(`carriage model: HTTP ${r.status}`);
  return r.arrayBuffer();
}).catch(e => { carBuf = null; throw e; });
// The batter level drops as the pump moves batter out. Each replay starts with a full bottle
// (extruder.capacity_mm3 in machine.json).
function fillBottle(car, usedMm3 = 0, capacityMm3 = 1) {
  const b = car.userData.batter;
  if (b) b.scale.y = clamp(BOTTLE_FULL * (1 - usedMm3 / capacityMm3), 2, BOTTLE_FULL);
}
function buildCarriage(onReady) {
  const g = new THREE.Group();
  g.userData = {rotor: null, batter: null};
  carriageBuffer().then(buf => new Promise((res, rej) => new GLTFLoader().parse(buf, "", res, rej))).then(gltf => {
    const m = gltf.scene; m.position.copy(L3(0, 0, ZB)); g.add(m);
    g.userData = {rotor: m.getObjectByName("rotor"), batter: m.getObjectByName("batter")};
    onReady?.();
  }).catch(e => console.error(e));
  return g;
}

class Combined {
  constructor() {
    this.root = $("#robotCard");
    this.stage = $("#c-stage");
    this.data = null; this.t = 0; this.playing = false; this.speed = 10; this.pending = false;
    this.seenId = undefined; this.playedId = null; this.req = 0; this.visible = false;
    this.planKey = null; this.uiAt = 0; this.stepKey = ""; this.flashAt = -1e9; this.state = null;
    this.panFloor = PAN_FLOOR; this.standLabel = null; this.cum = null; this.planError = null;
    this.viewer = new Viewer(this.stage, []);           // no labels here (the Design page has them); throws without WebGL
    this.viewer.frame = {y: -10, dist: 1450};           // also fit the camera mast above the frame
    this.viewer.setView("iso");
    this.viewer.onFrame = dt => this.onFrame(dt);
    bindToolbar(this.root, this.viewer);
    bindFullscreen(this.stage);
    this.buildScene();
    this.bindUI();
    this.viewer.load().then(() => {
      if (this.viewer.nodes.pan_reference) this.viewer.nodes.pan_reference.visible = false;   // the simulated pan replaces it
      for (const k of OLD_XCAR) if (this.viewer.nodes[k]) this.viewer.nodes[k].visible = false;   // the batter carriage replaces them
      this.applyGhost();
    }).catch(() => {});
  }

  // ---------------------------------------------------------- scene objects
  buildScene() {
    const S = this.viewer.scene;
    this.extras = new THREE.Group(); S.add(this.extras);
    this.panGroup = new THREE.Group(); this.camGroup = new THREE.Group(); this.pathGroup = new THREE.Group();
    this.extras.add(this.panGroup, this.camGroup, this.pathGroup);
    this.panLabel = new THREE.Vector3(); this.camPos = new THREE.Vector3();
    this.car = buildCarriage(() => { this.setBottle(0); this.apply(); });
    this.placeCarriage(0, 0, 0);
    this.stream = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 10), new THREE.MeshStandardMaterial({color: 0xf1dcae, roughness: 0.6}));
    this.stream.visible = false;
    this.extras.add(this.car, this.stream);
  }
  placeCarriage(dx, dy, lift) { this.car.position.copy(toThree([CARRIAGE[0] + dx, CARRIAGE[1] + dy, lift])); }
  setBottle(usedMm3) { fillBottle(this.car, usedMm3, this.data?.cfg.capacity_mm3); }
  usedAt(t) {                                           // batter the pump has pushed since the start, mm^3
    const f = this.data?.frames; if (!f || !this.cum) return 0;
    const i = clamp(upper(f.t, t) - 1, 0, f.t.length - 1);
    return this.cum[i] + (i < f.t.length - 1 ? f.qc[i] * (t - f.t[i]) : 0);
  }

  // machine (G-code) mm -> CAD mm: G-code (0, 0) is the nozzle at the front-left stops; z is above the pan floor
  g2cad(x, y, z) { return [HOME[0] + x, HOME[1] + y, this.panFloor + z]; }
  g2three(x, y, z) { return toThree(this.g2cad(x, y, z)); }
  carriageOffset(x, y) {                                // where the carriage centre is, from the middle of its travel
    const [nx, ny] = this.g2cad(x, y, 0);
    return [nx - NOZZLE_OFF[0] - CARRIAGE[0], ny - NOZZLE_OFF[1] - CARRIAGE[1]];
  }

  clearGroup(g) {
    for (const o of [...g.children]) {
      g.remove(o);
      o.traverse(c => { c.geometry?.dispose(); if (c.material) { c.material.uniforms?.map?.value?.dispose(); c.material.dispose(); } });
    }
  }

  buildPan(p) {
    this.clearGroup(this.panGroup);
    const r = p.flat_diameter_mm / 2, Rr = p.rim_diameter_mm / 2, h = p.wall_height_mm;
    const prof = [[0, 0], [r, 0], [r + (Rr - r) * 0.35, h * 0.12], [r + (Rr - r) * 0.72, h * 0.45], [r + (Rr - r) * 0.93, h * 0.86], [Rr, h]]
      .map(([a, b]) => new THREE.Vector2(a, b));
    const mat = new THREE.MeshStandardMaterial({color: 0x37393e, roughness: 0.55, metalness: 0.35, side: THREE.DoubleSide});
    const pan = new THREE.Mesh(new THREE.LatheGeometry(prof, 120), mat);
    const rim = new THREE.Mesh(new THREE.TorusGeometry(Rr, 2.2, 10, 160), mat); rim.rotation.x = Math.PI / 2; rim.position.y = h;
    const handle = new THREE.Mesh(new THREE.BoxGeometry(150, 9, 26), new THREE.MeshStandardMaterial({color: 0x1d1d20, roughness: 0.7}));
    handle.position.set(Rr + 70, h * 0.8, 0);
    const g = new THREE.Group(); g.add(pan, rim, handle);
    const c = this.g2three(p.center_mm[0], p.center_mm[1], 0);
    g.position.copy(c); this.panGroup.add(g);
    this.panLabel.copy(c).add(new THREE.Vector3(0, h, Rr));             // front rim
    this.viewer.panTarget.copy(c);
    // The pan sits on a hob that brings its floor z_draw_mm under the nozzle: ~37 mm tall at the CAD's leg
    // height. Lower legs reach a pan on the table instead (rail tops ~270 mm above it).
    const standH = c.y - GROUND;
    this.standLabel = null;
    if (standH > 1) {
      const dark = new THREE.MeshStandardMaterial({color: 0x2a2c30, roughness: 0.75});
      const top = new THREE.MeshStandardMaterial({color: 0x4b4f55, roughness: 0.5, metalness: 0.3});
      const base = new THREE.Mesh(new THREE.BoxGeometry(236, Math.max(standH - 4, 0.5), 236), dark);
      base.position.set(c.x, GROUND + Math.max(standH - 4, 0.5) / 2, c.z);
      const plate = new THREE.Mesh(new THREE.BoxGeometry(236, Math.min(4, standH), 236), top);
      plate.position.set(c.x, c.y - Math.min(4, standH) / 2, c.z);
      this.panGroup.add(base, plate);
      this.standLabel = new THREE.Vector3(c.x, GROUND + standH * 0.45, c.z + 118);
    }
  }

  buildCamera(cmm) {
    this.clearGroup(this.camGroup);
    if (!cmm) return;
    const C = this.g2three(cmm[0], cmm[1], cmm[2]);
    const [cx, cy] = this.data.cfg.pancake_center_mm;
    const target = this.g2three(cx, cy, 0);
    this.camPos.copy(C);
    const dark = new THREE.MeshStandardMaterial({color: 0x26282c, roughness: 0.6});
    const body = new THREE.Mesh(new THREE.BoxGeometry(30, 24, 36), dark);
    const lens = new THREE.Mesh(new THREE.CylinderGeometry(7, 8, 8, 20), new THREE.MeshStandardMaterial({color: 0x111215, roughness: 0.2, metalness: 0.6}));
    lens.rotation.x = Math.PI / 2; lens.position.z = 21; body.add(lens);
    body.position.copy(C); body.lookAt(target);
    // mast up from the rear rail and an arm out to the camera
    const railZ = toThree([0, Y - H / 2, 0]).z, top = C.y + 20;
    const mast = new THREE.Mesh(new THREE.BoxGeometry(6, top, 6), dark); mast.position.set(C.x, top / 2, railZ);
    const arm = new THREE.Mesh(new THREE.BoxGeometry(6, 6, Math.abs(railZ - C.z) + 6), dark); arm.position.set(C.x, top, (railZ + C.z) / 2);
    // field of view, flashed when a photo is taken
    const pts = [];
    for (const [sx, sz] of [[-1, -1], [1, -1], [1, 1], [-1, 1]]) pts.push(C.x, C.y, C.z, target.x + sx * 150, target.y + 0.5, target.z + sz * 150);
    const fg = new THREE.BufferGeometry(); fg.setAttribute("position", new THREE.Float32BufferAttribute(pts, 3));
    this.frustum = new THREE.LineSegments(fg, new THREE.LineBasicMaterial({color: 0xffd54a, transparent: true, opacity: 0}));
    this.camGroup.add(body, mast, arm, this.frustum);
  }

  buildPath(d) {
    this.clearGroup(this.pathGroup);
    const f = d.frames, draw = d.cfg.z_draw_mm + 0.05, n = f.t.length;
    const pos = [], col = [], segT = [], c = new THREE.Color();
    const colors = d.layers.map(L => new THREE.Color(shadeCss(L.shade))), t0s = d.layers.map(L => L.t0);
    for (let i = 0; i < n - 1; i++) {
      if (!(f.qc[i] > 0 && f.z[i] <= draw && f.z[i + 1] <= draw)) continue;
      const li = clamp(upper(t0s, f.t[i]) - 1, 0, d.layers.length - 1);
      c.copy(colors[li] || colors[colors.length - 1]);
      const a = this.g2three(f.x[i], f.y[i], 0), b = this.g2three(f.x[i + 1], f.y[i + 1], 0);
      pos.push(a.x, this.panFloor + 1.4, a.z, b.x, this.panFloor + 1.4, b.z);
      col.push(c.r, c.g, c.b, c.r, c.g, c.b);
      segT.push(f.t[i + 1]);
    }
    this.segT = segT;
    const mk = (opacity) => {
      const g = new THREE.BufferGeometry();
      g.setAttribute("position", new THREE.Float32BufferAttribute(pos, 3));
      g.setAttribute("color", new THREE.Float32BufferAttribute(col, 3));
      return new THREE.LineSegments(g, new THREE.LineBasicMaterial({vertexColors: true, transparent: opacity < 1, opacity}));
    };
    this.pathAll = mk(0.28); this.pathDone = mk(1);
    this.pathGroup.add(this.pathAll, this.pathDone);
    this.pathGroup.visible = this.showPath;
  }

  async buildBatter(b, layers, req) {
    this.batter = null;
    if (!b) return;
    const bytes = Uint8Array.from(atob(b.png), ch => ch.charCodeAt(0));
    const bmp = await createImageBitmap(new Blob([bytes], {type: "image/png"}), {colorSpaceConversion: "none", premultiplyAlpha: "none"});
    if (req !== this.req) return;                       // a newer pancake arrived meanwhile
    const [w, h] = b.size_px, cv = document.createElement("canvas"); cv.width = w; cv.height = h;
    const ctx = cv.getContext("2d", {willReadFrequently: true}); ctx.drawImage(bmp, 0, 0);
    const tex = new THREE.DataTexture(new Uint8Array(ctx.getImageData(0, 0, w, h).data.buffer), w, h, THREE.RGBAFormat);
    tex.magFilter = tex.minFilter = THREE.NearestFilter; tex.needsUpdate = true;
    const cols = Array.from({length: 8}, (_, i) => new THREE.Color(shadeCss(layers[Math.min(i, layers.length - 1)]?.shade)));
    const mat = new THREE.ShaderMaterial({uniforms: {map: {value: tex}, now: {value: this.t}, tstep: {value: b.t_step_s}, cols: {value: cols}},
                                          vertexShader: BATTER_VS, fragmentShader: BATTER_FS});
    const mm = b.mm_per_px, W = w * mm, Hh = h * mm;
    const mesh = new THREE.Mesh(new THREE.PlaneGeometry(W, Hh), mat);
    mesh.rotation.x = -Math.PI / 2;                     // plane +y -> machine +y (toward the back)
    // texel i is centred on origin + i * mm
    const p = this.g2three(b.origin_mm[0] - mm / 2 + W / 2, b.origin_mm[1] - mm / 2 + Hh / 2, 0);
    mesh.position.set(p.x, this.panFloor + 0.6, p.z);
    this.panGroup.add(mesh);
    this.batter = mat;
  }

  // ---------------------------------------------------------- data
  async loadLast() {
    const req = ++this.req;
    try {
      const d = await PB.api("/api/motion/last");
      if (req === this.req) await this.setData(d, req);
    } catch (e) { if (req === this.req) this.loadPlan(); }
  }
  async loadPlan() {
    const req = ++this.req;
    this.planKey = JSON.stringify(PB.spec);
    try {
      const d = await PB.api("/api/motion/plan", PB.spec);
      if (req === this.req) await this.setData(d, req);
    } catch (e) {
      if (req !== this.req) return;
      this.planError = e.message;                       // updateUI keeps it in the HUD over the previous design
      $("#c-hud").innerHTML = `<span class="bad">${PB.esc(e.message)}</span>`; this.hudHtml = null;
    }
  }
  async setData(d, req) {
    this.data = d; this.planError = null; this.t = 0; this.playing = false; this.pending = false; this.stepKey = "";
    const run = d.source !== "planned";
    this.panFloor = TIP_Z - d.cfg.z_draw_mm;           // the pan floor sits z_draw_mm under the fixed nozzle
    this.buildPan(d.pan);
    this.buildCamera(d.camera_mm);
    this.setPath(!d.batter);                            // planned: show the path, run: show the batter
    if (d.frames) this.buildPath(d);
    this.buildTimeline(d);
    this.colors = {cmd: PB.css("--muted"), out: PB.css("--accent"), line: PB.css("--line"), ink: PB.css("--ink"), head: PB.css("--danger")};
    this.cum = null;
    if (d.frames) {                                     // batter pushed so far, for the rotor and the bottle
      const f = d.frames, cum = new Float64Array(f.t.length);
      for (let i = 1; i < f.t.length; i++) cum[i] = cum[i - 1] + f.qc[i - 1] * (f.t[i] - f.t[i - 1]);
      this.cum = cum;
    }
    $("#c-play").disabled = !d.frames;
    await this.buildBatter(d.batter, d.layers, req);
    if (req !== this.req) return;
    this.apply(); this.updateUI(true);
    if (run && this.visible && this.playedId !== d.id) this.play();
  }

  // ---------------------------------------------------------- playback
  play() {
    if (!this.data?.frames) return;
    if (this.t >= this.data.duration_s - 1e-6) this.t = 0;
    this.playing = true; this.playedId = this.data.id; this.updateUI(true);
  }
  pause() { this.playing = false; this.updateUI(true); }
  seek(t) { if (!this.data?.frames) return; this.t = clamp(t, 0, this.data.duration_s); this.apply(); this.updateUI(true); }
  ended() {
    this.playing = false;
    const s = $("#results"); s.classList.remove("flash"); void s.offsetWidth; s.classList.add("flash");   // the pour is done: point at the numbers
    if (this.pending) { this.pending = false; this.loadLast(); }
  }
  onFrame(dt) {
    const d = this.data;
    if (this.playing && d?.frames) {
      const prev = this.t;
      this.t = Math.min(this.t + dt * this.speed, d.duration_s);
      if (d.layers.some(L => prev < L.t1 && this.t >= L.t1)) this.flashAt = performance.now();
      if (this.t >= d.duration_s) this.ended();
    }
    this.apply();
    if (this.frustum) this.frustum.material.opacity = clamp(1 - (performance.now() - this.flashAt) / 900, 0, 1) * 0.9;
    const now = performance.now();
    if (this.playing || now - this.uiAt > 250) this.drawFlow();
    if (now - this.uiAt > 100) { this.uiAt = now; this.updateUI(); }
  }
  apply() {
    const d = this.data; if (!d?.frames) return;
    const f = d.frames, n = f.t.length, t = this.t;
    const i = clamp(upper(f.t, t) - 1, 0, n - 1), j = Math.min(i + 1, n - 1);
    const a = j > i ? clamp((t - f.t[i]) / (f.t[j] - f.t[i]), 0, 1) : 0;
    const x = f.x[i] + (f.x[j] - f.x[i]) * a, y = f.y[i] + (f.y[j] - f.y[i]) * a, z = f.z[i] + (f.z[j] - f.z[i]) * a;
    const qc = f.qc[i], q = f.q ? f.q[i] : null;
    const [dx, dy] = this.carriageOffset(x, y);
    const cdx = clamp(dx, TRAVEL.x[0], TRAVEL.x[1]), cdy = clamp(dy, TRAVEL.y[0], TRAVEL.y[1]);
    const out = Math.abs(dx - cdx) > 0.5 || Math.abs(dy - cdy) > 0.5;
    this.viewer.setGantry(cdy, cdx);
    const lift = z - d.cfg.z_draw_mm;                   // always 0 without a Z axis: the nozzle is fixed
    this.placeCarriage(cdx, cdy, lift);
    const tip = toThree([CARRIAGE[0] + cdx + NOZZLE_OFF[0], CARRIAGE[1] + cdy + NOZZLE_OFF[1], TIP_Z + lift]);
    const used = this.usedAt(t);
    const rotor = this.car.userData.rotor;              // counter-clockwise from the front pumps; back for the suck-back
    if (rotor) rotor.rotation.z = 2 * Math.PI * used / d.cfg.mm3_per_unit;   // one turn per pump unit
    this.setBottle(used);
    // batter falling from the nozzle: the simulated outflow (it keeps coming briefly after the pump stops), or the command when planned
    const flow = q ?? (z <= d.cfg.z_draw_mm + 0.05 ? Math.max(qc, 0) : 0);
    const gap = tip.y - (this.panFloor + 0.6);
    this.stream.visible = flow > 3 && gap > 0.2;
    if (this.stream.visible) {
      const r = clamp(Math.sqrt(flow / 105) * 1.5, 0.5, 3.2);
      this.stream.scale.set(r, gap, r); this.stream.position.set(tip.x, this.panFloor + 0.6 + gap / 2, tip.z);
    }
    if (this.batter) this.batter.uniforms.now.value = t;
    if (this.pathDone) this.pathDone.geometry.setDrawRange(0, 2 * upper(this.segT, t));
    this.state = {x, y, z, qc, q, dx, dy, out};
  }

  // ---------------------------------------------------------- UI
  bindUI() {
    $("#c-play").addEventListener("click", () => this.playing ? this.pause() : this.play());
    $("#c-speed").addEventListener("change", e => { this.speed = +e.target.value; });
    $("#c-t-path").addEventListener("click", () => this.setPath(!this.showPath));
    $("#c-t-ghost").addEventListener("click", () => { this.ghost = !this.ghost; $("#c-t-ghost").setAttribute("aria-pressed", String(this.ghost)); this.applyGhost(); });
    const tl = $("#c-timeline");
    const seekAt = e => { const r = tl.getBoundingClientRect(); this.seek((e.clientX - r.left) / r.width * (this.data?.duration_s || 0)); };
    tl.addEventListener("pointerdown", e => { tl.setPointerCapture(e.pointerId); this.dragging = true; seekAt(e); });
    tl.addEventListener("pointermove", e => { if (this.dragging) seekAt(e); });
    tl.addEventListener("pointerup", () => { this.dragging = false; });
    tl.addEventListener("keydown", e => {
      const step = e.shiftKey ? 30 : 5, k = e.key;
      if (k === "ArrowRight" || k === "ArrowUp") this.seek(this.t + step);
      else if (k === "ArrowLeft" || k === "ArrowDown") this.seek(this.t - step);
      else if (k === "Home") this.seek(0);
      else if (k === "End") this.seek(this.data?.duration_s || 0);
      else if (k === " ") this.playing ? this.pause() : this.play();
      else return;
      e.preventDefault();
    });
    document.addEventListener("pb:status", e => this.onStatus(e.detail));
    new ResizeObserver(() => this.drawFlow()).observe($("#c-flow"));
  }
  setPath(on) { this.showPath = on; this.pathGroup.visible = on; $("#c-t-path").setAttribute("aria-pressed", String(on)); }
  applyGhost() {
    this.viewer.root?.traverse(o => {
      if (!o.isMesh) return;
      const pan = o.name.includes("pan");
      o.material.transparent = this.ghost || pan;
      o.material.opacity = this.ghost ? 0.16 : pan ? 0.35 : 1;
      o.material.depthWrite = !this.ghost;
    });
  }

  show() {
    this.visible = true; this.viewer.start();
    if (!this.data) return;                             // the next status poll decides: last pancake or a plan
    if (this.data.source === "planned" && this.planKey !== JSON.stringify(PB.spec)) this.loadPlan();   // the design changed
    else if (this.data.source !== "planned" && this.playedId !== this.data.id) this.play();
  }
  hide() { this.visible = false; this.viewer.stop(); }

  onStatus(s) {
    const id = s.motion_id;                             // changes whenever a pancake is made or the griddle cleared
    if (id !== this.seenId) {
      const first = this.seenId === undefined;
      this.seenId = id;
      if (id != null) {
        if (!first) PB.refreshLearning().catch(() => {});   // a pancake was made: new point on the curves (also while training)
        if (this.playing && this.data?.source !== "planned") this.pending = true;   // let the current replay finish
        else this.loadLast();
      } else if (first || this.data?.source !== "planned") {
        this.loadPlan();                                  // nothing made yet, or the griddle was cleared
      }
    }
    // showing a plan and the design changed (e.g. a ?prompt= link was just interpreted): plan again
    else if (this.visible && this.data?.source === "planned" && !this.playing && this.planKey !== JSON.stringify(PB.spec)) this.loadPlan();
    this.busyNote = s.busy;
  }
  buildTimeline(d) {
    const bands = $("#c-timeline .bands"); bands.innerHTML = "";
    const dur = d.duration_s || 1, pct = v => `${(v / dur * 100).toFixed(3)}%`;
    for (const L of d.layers) {
      const a = document.createElement("div"); a.style.left = pct(L.t0); a.style.width = pct(L.t1 - L.t0);
      a.style.background = shadeCss(L.shade); a.style.boxShadow = "inset 0 0 0 1px rgba(0,0,0,.14)";
      a.title = `Layer ${L.index + 1}: ${L.shade}, ${L.strokes} strokes`; bands.appendChild(a);
      const p = document.createElement("div"); p.className = "photo"; p.style.left = pct(L.t1); p.title = "photo + measure"; bands.appendChild(p);
      if (L.dwell_s > 0) {
        const c = document.createElement("div"); c.className = "cook"; c.style.left = pct(L.t1); c.style.width = pct(L.dwell_s);
        c.title = `cooking ${L.dwell_s} s so this layer browns darker`; bands.appendChild(c);
      }
    }
    $("#c-timeline").setAttribute("aria-valuemax", String(Math.round(dur)));
  }

  // where in the job are we? -> {layer, stage text, stroke}
  where() {
    const d = this.data, t = this.t;
    for (const L of d.layers) {
      if (t < L.t1) {
        if (t < L.t0) return {L, text: "Waiting"};
        const k = upper(L.stroke_t, t), st = this.state;
        const dispensing = st && st.qc > 0 && st.z <= d.cfg.z_draw_mm + 0.05;
        const parking = k >= L.strokes && !dispensing;
        return {L, k, text: `Layer ${L.index + 1} of ${d.layers.length} · ${L.shade} · ` +
          (parking ? "parking for the photo" : `stroke ${Math.max(k, 1)} of ${L.strokes}${dispensing ? " · piping" : " · moving"}`)};
      }
      if (t < L.t1 + L.dwell_s) return {L, cooking: true, text: `Photo + measure done · cooking ${fmtTime(L.t1 + L.dwell_s - t)} left`};
    }
    return {done: true, text: d.source === "planned" ? "Done (planned)" : `Done · score ${d.score == null ? "–" : Math.round(d.score)}`};
  }

  updateUI(force) {
    const d = this.data;
    if (!d?.frames) return;
    const t = this.t, dur = d.duration_s;
    $("#c-play").textContent = this.playing ? "❚❚ Pause" : t >= dur - 1e-6 ? "↺ Replay" : "▶ Play";
    $("#c-time").textContent = `${fmtTime(t)} / ${fmtTime(dur)}`;
    $("#c-timeline .playhead").style.left = `${(t / dur * 100).toFixed(3)}%`;
    const w = this.where();
    $("#c-timeline").setAttribute("aria-valuenow", String(Math.round(t)));
    $("#c-timeline").setAttribute("aria-valuetext", `${fmtTime(t)} of ${fmtTime(dur)}: ${w.text}`);
    // heads-up line over the 3D view
    const st = this.state, hud = [`<span>${PB.esc(w.text)}</span>`];
    if (this.planError) hud.unshift(`<span class="bad">${PB.esc(this.planError)} · the view still shows the previous design</span>`);
    if (st?.out) hud.push(`<span class="bad">Past the frame's travel: ${PB.esc(this.travelText(st.dx, st.dy))}</span>`);
    if (this.busyNote) hud.push(`<span>Machine working on a new pancake…</span>`);
    if (this.pending) hud.push(`<span>A newer pancake is ready; it plays next</span>`);
    const hudHtml = hud.join("");
    if (hudHtml !== this.hudHtml) { this.hudHtml = hudHtml; $("#c-hud").innerHTML = hudHtml; }
    // steps of the loop
    const items = d.layers.map(L => {
      const state = t >= L.t1 + L.dwell_s ? "done" : t >= L.t0 ? "now" : "";
      const after = L.dwell_s > 0 ? `photo + measure, then cook ${L.dwell_s} s` : "photo + measure";
      return [state, `Layer ${L.index + 1}: ${L.shade}${L.shade === "light" ? " (base)" : ""}, ${L.strokes} stroke${L.strokes === 1 ? "" : "s"}`, `${fmtTime(L.t0)}–${fmtTime(L.t1)} · ${after}`];
    });
    const last = d.source === "planned" ? ["", "Score + learning update", "after Make it!"]
      : [t >= dur - 1e-6 ? "done" : "", `Score ${d.score == null ? "–" : Math.round(d.score)} · learner updated`, "flow model + XY registration for the next pancake"];
    items.push(last);
    const key = items.map(i => i[0]).join("|") + d.id;
    if (force || key !== this.stepKey) {
      this.stepKey = key;
      $("#c-steps").innerHTML = items.map(([s, a, b]) => `<li class="${s}"><span>${PB.esc(a)}<small>${PB.esc(b)}</small></span></li>`).join("");
    }
    // numbers
    if (st) {
      const rows = [
        ["Nozzle (G-code)", `X ${st.x.toFixed(1)} Y ${st.y.toFixed(1)}`],
        ["Nozzle height", `${st.z.toFixed(0)} mm above the pan floor${d.cfg.z_enabled ? "" : " (fixed)"}`],
        ["Gantry Y", `${signed(st.dy)} mm from middle`, st.dy < TRAVEL.y[0] - 0.5 || st.dy > TRAVEL.y[1] + 0.5],
        ["X carriage", `${signed(st.dx)} mm from middle`, st.dx < TRAVEL.x[0] - 0.5 || st.dx > TRAVEL.x[1] + 0.5],
        ["Pump command", `${Math.round(st.qc)} mm³/s`],
        ["Batter out", st.q == null ? "– (not made yet)" : `${Math.round(st.q)} mm³/s`],
      ];
      $("#c-now").innerHTML = rows.map(([k, v, bad]) => `<div><dt>${k}</dt><dd class="${bad ? "bad" : ""}">${PB.esc(v)}</dd></div>`).join("");
    }    if (force) this.drawFlow();                         // paused (load, seek, stop): onFrame only redraws while playing
  }
  travelText(dx, dy) {
    const parts = [];
    if (dx < TRAVEL.x[0] - 0.5 || dx > TRAVEL.x[1] + 0.5) parts.push(`X ${signed(dx)} mm (stops at ${signed(TRAVEL.x[0])} / ${signed(TRAVEL.x[1])})`);
    if (dy < TRAVEL.y[0] - 0.5 || dy > TRAVEL.y[1] + 0.5) parts.push(`Y ${signed(dy)} mm (stops at ${signed(TRAVEL.y[0])} / ${signed(TRAVEL.y[1])})`);
    return parts.join(", ");
  }

  drawFlow() {
    const cv = $("#c-flow"), w = cv.clientWidth, h = cv.clientHeight;
    if (!w || !h) return;
    const dpr = Math.min(window.devicePixelRatio, 2);
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) { cv.width = Math.round(w * dpr); cv.height = Math.round(h * dpr); }
    const ctx = cv.getContext("2d"); ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, w, h);
    const d = this.data; if (!d?.frames || !this.colors) return;
    const f = d.frames, n = f.t.length, C = this.colors;
    const win = clamp(this.speed * 0.8, 6, 60), tR = this.t + win * 0.15, tL = tR - win;
    const lo = -320, hi = 320, pl = 36, pr = 6, pt = 6, pb = 16;
    const xs = t => pl + (t - tL) / win * (w - pl - pr), ys = q => pt + (hi - clamp(q, lo, hi)) / (hi - lo) * (h - pt - pb);
    ctx.font = "10px system-ui, sans-serif"; ctx.fillStyle = C.ink; ctx.globalAlpha = 0.6; ctx.textAlign = "right"; ctx.textBaseline = "middle";
    for (const v of [300, 0, -300]) {
      ctx.fillText(v > 0 ? "+" + v : String(v), pl - 6, ys(v));
      ctx.strokeStyle = C.line; ctx.lineWidth = 1; ctx.beginPath(); ctx.moveTo(pl, ys(v)); ctx.lineTo(w - pr, ys(v)); ctx.stroke();
    }
    ctx.textAlign = "left"; ctx.textBaseline = "alphabetic"; ctx.fillText(`mm³/s · last ${Math.round(win * 0.85)} s`, pl, h - 3);
    ctx.globalAlpha = 1;
    const i0 = Math.max(upper(f.t, tL) - 1, 0), i1 = Math.min(upper(f.t, tR), n - 1);
    const series = (arr, color, dash, lw) => {
      if (!arr) return;
      ctx.strokeStyle = color; ctx.lineWidth = lw; ctx.setLineDash(dash); ctx.beginPath();
      for (let i = i0; i <= i1; i++) {
        const tA = Math.max(f.t[i], tL), tB = Math.min(i + 1 < n ? f.t[i + 1] : f.t[i], tR, this.t);
        if (tA > this.t) break;                          // draw up to the playhead only
        const y = ys(arr[i]);
        if (i === i0) ctx.moveTo(xs(tA), y); else ctx.lineTo(xs(tA), y);
        ctx.lineTo(xs(Math.max(tB, tA)), y);
      }
      ctx.stroke(); ctx.setLineDash([]);
    };
    series(f.qc, C.cmd, [4, 3], 1.5);
    series(f.q, C.out, [], 2);
    ctx.strokeStyle = C.head; ctx.lineWidth = 1.5; ctx.beginPath(); ctx.moveTo(xs(this.t), pt); ctx.lineTo(xs(this.t), h - pb); ctx.stroke();
  }
}

// ------------------------------------------------------------ page switching
let mech = null, comb = null, combFailed = false;
function onPage(p) {
  if (p === "design") { mech ||= initMechanics(); mech?.show(); } else mech?.hide();
  if (p === "sim") {
    if (!comb && !combFailed) {
      try { comb = new Combined(); } catch (e) { combFailed = true; webglFailed($("#c-stage"), e); }
    }
    comb?.show();
  } else comb?.hide();
}
document.addEventListener("pb:page", e => onPage(e.detail));
onPage(PB.page);
