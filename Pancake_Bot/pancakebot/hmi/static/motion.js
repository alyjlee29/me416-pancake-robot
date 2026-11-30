// Pancake Bot HMI: the two 3D pages.
//   2 Mechanical motion  the CAD prototype of the X/Y/Z gantry (30 Nov 2026), moved by hand. Its dimensions
//                        are the true ones: config/machine.json takes its travel, pan and park from it.
//   3 Combined           the same model driven by a real job: the gantry follows the simulated G-code,
//                        batter appears where the simulated dispenser put it, the camera photographs
//                        each layer and the learner scores the pancake.
// Loaded as an ES module after app.js, which provides window.pancake (shared state and helpers).
import * as THREE from "three";
import {OrbitControls} from "three/addons/controls/OrbitControls.js";
import {GLTFLoader} from "three/addons/loaders/GLTFLoader.js";

const PB = window.pancake;
const $ = (s, e = document) => e.querySelector(s);
const $$ = (s, e = document) => [...e.querySelectorAll(s)];
const clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const MODEL_URL = "/static/models/prototype_nov30.glb";

// ------------------------------------------------------------ CAD facts (prototype, 30 Nov 2026)
// CAD machine coordinates in mm: x to the right, y toward the back, z up, rail tops at z = 0.
const X = 378.8, Y = 430.8, H = 12.7, R = 25.4, YB = 215, ZB = 40.4, ZYB = 20.75, ZXB = 75,
      ZFLOOR = -296.5, GROUND = -304, YM = Y + 33.42, XR = X - H, XL = H;
// Clear travel in mm from the middle, from the prototype's collision check (5 mm steps).
const TRAVEL = {x: [-105, 120], y: [-145, 145]};
// X carriage centre with both axes in the middle. The dispenser isn't in the CAD yet, so the
// nozzle is drawn hanging straight below this point.
const CARRIAGE = [189.15, 214.9];
// G-code (0, 0): the nozzle with both axes at their front-left stops (home). config/machine.json
// uses the same frame: workspace_mm = the clear travel, pancake_center_mm = the frame middle.
const HOME = [CARRIAGE[0] + TRAVEL.x[0], CARRIAGE[1] + TRAVEL.y[0]];
const SPOOL_BOTTOM = [183.9, 251.9, 87.9];  // where the Z string leaves the spool, at rest
const CAD_PAN = {rim: 254, wall: 40};      // the CAD's reference pan: 10", centred under the frame, on the table
const PAN_FLOOR = GROUND + 3;              // its cooking surface
const NOZZLE_BODY_TOP = 70;                // schematic dispenser: tip -> top of body, mm

const GANTRY = ["y_carriage_left", "y_carriage_right", "x_beam", "x_motor", "x_shaft", "x_pulleys", "x_belt", "x_carriage", "z_motor", "z_shaft", "z_spool"];
const XCAR = ["x_carriage", "z_motor", "z_shaft", "z_spool"];
const GROUPS = {
  "Frame": ["rails", "posts", "gussets", "brackets"],
  "Legs": ["leg_tubes", "leg_pins", "leg_pads"],
  "Y drive": ["y_motor_holders", "caps", "y_motors", "y_shafts", "y_pulleys"],
  "Belts": ["y_belts", "x_belt"],
  "Gantry": ["y_carriage_left", "y_carriage_right", "x_beam", "x_motor", "x_shaft", "x_pulleys"],
  "X carriage + Z": ["x_carriage", "z_motor", "z_shaft", "z_spool"],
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
  ["x_carriage", "X carriage (mkII)", "1"], ["z_motor", "Z motor, NEMA 17", "1"], ["z_spool", "Z spool", "1"],
  ["pan_reference", "10 in pan, reference only", "—"],
];
// labels: [text, [x,y,z] in CAD coords, moves with: s(tatic) / g(antry) / x (carriage)]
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
  ["X carriage", [X / 2 + 18, YB - 23, ZB + 40], "x"],
  ["Z motor", [181, 205, 132], "x"],
  ["Z spool", [184, 264, 120], "x"],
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
    const w = this.stage.clientWidth, h = this.stage.clientHeight, v = this.v;
    for (const L of this.labs) {
      if (!this.showLabels) { L.el.classList.add("hide"); continue; }
      if (typeof L.p === "function") {
        const p = L.p(); if (!p) { L.el.classList.add("hide"); continue; }
        v.copy(p);
      } else {
        v.copy(L.p); if (L.m !== "s" && L.m !== "n") v.z -= this.dy; if (L.m === "x") v.x += this.dx;
      }
      const world = v.clone();
      const g = L.m === "x" ? "X carriage + Z" : L.m === "g" ? "Gantry" : null;
      v.project(this.cam);
      const vis = v.z < 1 && Math.abs(v.x) < 1.05 && Math.abs(v.y) < 1.05 && (!g || this.groupOn[g] !== false) && !this.occluded(L, world);
      L.el.classList.toggle("hide", !vis);
      if (vis) { L.el.style.left = ((v.x + 1) / 2 * w) + "px"; L.el.style.top = ((1 - v.y) / 2 * h) + "px"; }
    }
  }
}

function bindToolbar(root, viewer) {
  const cams = $$("[data-cam]", root);
  cams.forEach(b => b.addEventListener("click", () => {
    viewer.setView(b.dataset.cam);
    cams.forEach(x => x.setAttribute("aria-pressed", String(x === b)));
  }));
  const tl = $(".t-labels", root);
  tl.addEventListener("click", () => { viewer.showLabels = !viewer.showLabels; tl.setAttribute("aria-pressed", String(viewer.showLabels)); });
}

function webglFailed(stage, e) {
  console.error(e);
  $(".loading", stage).textContent = "3D needs WebGL, which this browser has turned off.";
}

// ------------------------------------------------------------ page 2: mechanical motion (the prototype)
function initMechanics() {
  const root = $("#view-motion"), stage = $("#m-stage");
  let viewer;
  try { viewer = new Viewer(stage, LABELS); } catch (e) { webglFailed(stage, e); return null; }
  bindToolbar(root, viewer);
  const out = (dv, axis) => `${dv > 0 ? "+" : ""}${dv} mm from middle ${dv < 0 ? `(toward ${axis[0]})` : dv > 0 ? `(toward ${axis[1]})` : ""}`;
  const move = () => {
    const dy = +$("#m-sy").value, dx = +$("#m-sx").value;
    viewer.setGantry(dy, dx);
    $("#m-oy").textContent = out(dy, ["front", "back"]);
    $("#m-ox").textContent = out(dx, ["left", "right"]);
  };
  $("#m-sy").addEventListener("input", move); $("#m-sx").addEventListener("input", move);
  for (const [g] of Object.entries(GROUPS)) {
    const b = document.createElement("button"); b.textContent = g; b.setAttribute("aria-pressed", "true");
    b.addEventListener("click", () => { const on = b.getAttribute("aria-pressed") !== "true"; b.setAttribute("aria-pressed", String(on)); viewer.setGroup(g, on); });
    $("#m-groups").appendChild(b);
  }
  viewer.load().then(() => {
    move();
    const ul = $("#m-parts");
    for (const [k, txt, q] of PARTS) {
      let col = "#888"; viewer.nodes[k]?.traverse(o => { if (o.isMesh) col = "#" + o.material.color.getHexString(THREE.SRGBColorSpace); });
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

class Combined {
  constructor() {
    this.root = $("#view-combined");
    this.stage = $("#c-stage");
    this.data = null; this.t = 0; this.playing = false; this.speed = 10; this.pending = false;
    this.seenId = undefined; this.playedId = null; this.req = 0; this.visible = false;
    this.planKey = null; this.uiAt = 0; this.stepKey = ""; this.flashAt = -1e9; this.state = null;
    const labels = [
      ["Gantry (moves in Y)", [XL - 10, YB + 20, 62], "g"],
      ["X carriage", [X / 2 + 18, YB - 23, ZB + 40], "x"],
      ["Z spool", [184, 264, 120], "x"],
      ["Nozzle (drawn schematically)", () => this.nozzle.visible ? this.nozzle.position.clone().setY(this.nozzle.position.y + NOZZLE_BODY_TOP) : null, "n"],
      ["Camera (simulated)", () => this.camGroup.children.length ? this.camPos.clone().setY(this.camPos.y + 18) : null, "n"],
      ["Pan (simulated)", () => this.panGroup.children.length ? this.panLabel : null, "n"],
    ];
    this.viewer = new Viewer(this.stage, labels);       // throws without WebGL (caller handles)
    this.viewer.frame = {y: -70, dist: 1300};           // also fit the camera mast above the frame
    this.viewer.setView("iso");
    this.viewer.onFrame = dt => this.onFrame(dt);
    bindToolbar(this.root, this.viewer);
    this.buildScene();
    this.bindUI();
    this.viewer.load().then(() => {
      if (this.viewer.nodes.pan_reference) this.viewer.nodes.pan_reference.visible = false;   // the simulated pan replaces it
      this.applyGhost();
    }).catch(() => {});
    PB.api("/api/learning").then(d => this.drawCharts(d)).catch(() => {});
  }

  // ---------------------------------------------------------- scene objects
  buildScene() {
    const S = this.viewer.scene;
    this.extras = new THREE.Group(); S.add(this.extras);
    this.panGroup = new THREE.Group(); this.camGroup = new THREE.Group(); this.pathGroup = new THREE.Group();
    this.extras.add(this.panGroup, this.camGroup, this.pathGroup);
    this.panLabel = new THREE.Vector3(); this.camPos = new THREE.Vector3();
    // schematic dispenser: nozzle cone + body, hung from the Z spool by a string (not in the CAD yet)
    const noz = this.nozzle = new THREE.Group();
    const tipMat = new THREE.MeshStandardMaterial({color: 0x9aa3ab, roughness: 0.4, metalness: 0.5});
    const bodyMat = new THREE.MeshStandardMaterial({color: 0xece6d8, roughness: 0.5});
    const cone = new THREE.Mesh(new THREE.CylinderGeometry(9, 1.6, 14, 24), tipMat); cone.position.y = 7;
    const body = new THREE.Mesh(new THREE.CylinderGeometry(15, 15, NOZZLE_BODY_TOP - 14, 28), bodyMat);
    body.position.y = 14 + (NOZZLE_BODY_TOP - 14) / 2;
    noz.add(cone, body); noz.visible = false;
    const sg = new THREE.BufferGeometry(); sg.setAttribute("position", new THREE.BufferAttribute(new Float32Array(6), 3));
    this.string = new THREE.Line(sg, new THREE.LineBasicMaterial({color: 0x2b2118})); this.string.frustumCulled = false; this.string.visible = false;
    this.stream = new THREE.Mesh(new THREE.CylinderGeometry(1, 1, 1, 10), new THREE.MeshStandardMaterial({color: 0xf1dcae, roughness: 0.6}));
    this.stream.visible = false;
    this.extras.add(noz, this.string, this.stream);
  }

  // machine (G-code) mm -> CAD mm: G-code (0, 0) is the nozzle at the front-left stops
  g2cad(x, y, z) { return [HOME[0] + x, HOME[1] + y, PAN_FLOOR + z]; }
  g2three(x, y, z) { return toThree(this.g2cad(x, y, z)); }
  carriageOffset(x, y) { const [nx, ny] = this.g2cad(x, y, 0); return [nx - CARRIAGE[0], ny - CARRIAGE[1]]; }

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
      pos.push(a.x, PAN_FLOOR + 1.4, a.z, b.x, PAN_FLOOR + 1.4, b.z);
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
    mesh.position.set(p.x, PAN_FLOOR + 0.6, p.z);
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
    $("#c-src").textContent = "Planning…";
    try {
      const d = await PB.api("/api/motion/plan", PB.spec);
      if (req === this.req) await this.setData(d, req);
    } catch (e) {
      if (req !== this.req) return;
      $("#c-src").textContent = e.message;
    }
  }
  async setData(d, req) {
    this.data = d; this.t = 0; this.playing = false; this.pending = false; this.stepKey = "";
    const run = d.source !== "planned";
    $("#c-title").textContent = d.title || "Pancake";
    $("#c-src").textContent = d.source === "run" ? `Last pancake made on the ${d.machine === "hil" ? "hardware-in-the-loop rig" : "simulator"}: real motion, real dispenser output.`
      : d.source === "run_planned" ? "Last pancake made on the robot. Its planned motion is shown (the robot reports no batter)."
      : "Planned motion for the design on tab 1. Press Make it! to see the batter, the camera check and the learning.";
    $("#c-stamp").textContent = run ? `last run${d.score != null ? ` · score ${Math.round(d.score)}` : ""}` : "planned, not made yet";
    const cat = {text: "text", shape: "shape", logo: "logo"}[d.category] || "all";
    $("#c-train").textContent = cat === "all" ? "Train 6 of each class" : `Train 6 more (${cat})`;
    $("#c-train").dataset.cls = cat;
    this.buildPan(d.pan);
    this.buildCamera(d.camera_mm);
    this.setPath(!d.batter);                            // planned: show the path, run: show the batter
    if (d.frames) this.buildPath(d);
    this.buildTimeline(d);
    this.fitCheck(d);
    this.colors = {cmd: PB.css("--muted"), out: PB.css("--accent"), line: PB.css("--line"), ink: PB.css("--ink"), head: PB.css("--danger")};
    this.nozzle.visible = this.string.visible = !!d.frames;
    $("#c-play").disabled = !d.frames;
    await this.buildBatter(d.batter, d.layers, req);
    if (req !== this.req) return;
    this.apply(); this.updateUI(true);
    if (run && $("#c-auto").checked && this.visible && this.playedId !== d.id) this.play();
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
    const s = $("#c-result .score"); if (s) { s.classList.remove("flash"); void s.offsetWidth; s.classList.add("flash"); }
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
    const tip = toThree([CARRIAGE[0] + cdx, CARRIAGE[1] + cdy, PAN_FLOOR + z]);
    this.nozzle.position.copy(tip);
    const sp = this.string.geometry.attributes.position, s0 = toThree([SPOOL_BOTTOM[0] + cdx, SPOOL_BOTTOM[1] + cdy, SPOOL_BOTTOM[2]]);
    sp.setXYZ(0, s0.x, s0.y, s0.z); sp.setXYZ(1, tip.x, tip.y + NOZZLE_BODY_TOP, tip.z); sp.needsUpdate = true;
    // batter leaving the nozzle: the simulated outflow (it oozes after the pump stops), or the command when planned
    const flow = q ?? (z <= d.cfg.z_draw_mm + 0.05 ? Math.max(qc, 0) : 0);
    const gap = tip.y - (PAN_FLOOR + 0.6);
    this.stream.visible = flow > 3 && gap > 0.2;
    if (this.stream.visible) {
      const r = clamp(Math.sqrt(flow / 105) * 1.5, 0.5, 3.2);
      this.stream.scale.set(r, gap, r); this.stream.position.set(tip.x, PAN_FLOOR + 0.6 + gap / 2, tip.z);
    }
    if (this.batter) this.batter.uniforms.now.value = t;
    if (this.pathDone) this.pathDone.geometry.setDrawRange(0, 2 * upper(this.segT, t));
    this.state = {x, y, z, qc, q, dx, dy, out};
  }

  // ---------------------------------------------------------- UI
  bindUI() {
    $("#c-play").addEventListener("click", () => this.playing ? this.pause() : this.play());
    $("#c-speed").addEventListener("change", e => { this.speed = +e.target.value; });
    $("#c-plan").addEventListener("click", () => this.loadPlan());
    $("#c-make").addEventListener("click", async () => {
      PB.mode = $("#c-mode").value;
      if (await PB.make($("#c-mode").value)) { this.busyNote = true; this.updateUI(true); }
    });
    $("#c-mode").addEventListener("change", e => { PB.mode = e.target.value; });
    $("#c-train").addEventListener("click", e => PB.train(e.currentTarget.dataset.cls || "all", 6));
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
    document.addEventListener("pb:learning", e => this.drawCharts(e.detail));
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
  drawCharts(d) { PB.drawCharts($("#c-charts"), d, true); }

  show() {
    this.visible = true; this.viewer.start();
    $("#c-mode").value = PB.mode;
    if (!this.data) return;                             // the next status poll decides: last pancake or a plan
    if (this.data.source === "planned" && this.planKey !== JSON.stringify(PB.spec)) this.loadPlan();   // design changed on tab 1
    else if (this.data && this.data.source !== "planned" && $("#c-auto").checked && this.playedId !== this.data.id) this.play();
  }
  hide() { this.visible = false; this.viewer.stop(); }

  onStatus(s) {
    $("#c-make").disabled = $("#c-train").disabled = s.busy;
    const id = s.motion_id;                             // changes whenever a pancake is made or the griddle cleared
    if (id !== this.seenId) {
      const first = this.seenId === undefined;
      this.seenId = id;
      if (id != null) {
        $("#c-img").src = `/api/image/overlay.jpg?t=${id}`;
        if (!first) PB.refreshLearning().catch(() => {});   // a pancake was made: new point on the curves (also while training)
        if (this.playing && this.data?.source !== "planned") this.pending = true;   // let the current replay finish
        else this.loadLast();
      } else if (first || this.data?.source !== "planned") {
        $("#c-img").removeAttribute("src");               // nothing made yet, or the griddle was cleared
        this.loadPlan();
      }
    }
    // showing a plan and the design changed (e.g. a ?prompt= link was just interpreted): plan again
    else if (this.visible && this.data?.source === "planned" && !this.playing && this.planKey !== JSON.stringify(PB.spec)) this.loadPlan();
    $("#c-imgNote").textContent = $("#c-img").getAttribute("src") ? "" : "no pancake yet";
    this.renderResult(s.last);
    this.busyNote = s.busy;
  }
  renderResult(L) {
    const box = $("#c-result"), key = L ? JSON.stringify(L) : "";
    if (key === this.resultKey) return;
    this.resultKey = key;
    if (!L) { box.innerHTML = ""; return; }
    const f = (x, d = 2) => x === null || x === undefined ? "–" : (+x).toFixed(d);
    box.innerHTML = `<div class="score">${f(L.score, 0)}</div><div><b>${PB.esc(L.title)}</b></div>
      <div>shape F1 ${f(L.detail_f1)} · line width error ${L.width_rel_rmse == null ? "–" : Math.round(L.width_rel_rmse * 100) + "%"}</div>
      <div>position offset ${L.offset_mm ? L.offset_mm.map(v => f(v, 1)).join(", ") + " mm" : "–"}</div>
      <div>fill holes ${L.fill_holes == null ? "–" : (L.fill_holes * 100).toFixed(1) + "%"}</div>`;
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
        ["Nozzle (G-code)", `X ${st.x.toFixed(1)} Y ${st.y.toFixed(1)} Z ${st.z.toFixed(1)}`],
        ["Gantry Y", `${signed(st.dy)} mm from middle`, st.dy < TRAVEL.y[0] - 0.5 || st.dy > TRAVEL.y[1] + 0.5],
        ["X carriage", `${signed(st.dx)} mm from middle`, st.dx < TRAVEL.x[0] - 0.5 || st.dx > TRAVEL.x[1] + 0.5],
        ["Pump command", `${Math.round(st.qc)} mm³/s`],
        ["Batter out", st.q == null ? "– (not made yet)" : `${Math.round(st.q)} mm³/s`],
      ];
      $("#c-now").innerHTML = rows.map(([k, v, bad]) => `<dt>${k}</dt><dd class="${bad ? "bad" : ""}">${PB.esc(v)}</dd>`).join("");
    }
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

  fitCheck(d) {
    const box = $("#c-fit"), items = [], cfg = d.cfg, r = v => Math.round(v);
    const inside = ([dx, dy]) => dx >= TRAVEL.x[0] - 0.5 && dx <= TRAVEL.x[1] + 0.5 && dy >= TRAVEL.y[0] - 0.5 && dy <= TRAVEL.y[1] + 0.5;
    const where = ([dx, dy]) => `${r(Math.abs(dx))} mm ${dx < 0 ? "left" : "right"} and ${r(Math.abs(dy))} mm ${dy < 0 ? "in front" : "behind"} of the middle`;
    const travel = `X ${signed(TRAVEL.x[0])}…${signed(TRAVEL.x[1])}, Y ${signed(TRAVEL.y[0])}…${signed(TRAVEL.y[1])}`;
    if (d.frames) {
      const f = d.frames, draw = cfg.z_draw_mm + 0.05;
      let x0 = Infinity, x1 = -Infinity, y0 = Infinity, y1 = -Infinity;
      for (let i = 0; i < f.t.length; i++) {
        if (!(f.qc[i] > 0 && f.z[i] <= draw)) continue;
        const [dx, dy] = this.carriageOffset(f.x[i], f.y[i]);
        x0 = Math.min(x0, dx); x1 = Math.max(x1, dx); y0 = Math.min(y0, dy); y1 = Math.max(y1, dy);
      }
      if (x0 <= x1) {
        const ok = inside([x0, y0]) && inside([x1, y1]);
        items.push([ok ? "ok" : "", ok ? "The drawing fits inside the travel" : "Part of the drawing is past the stops",
          `Nozzle while piping: X ${signed(x0)}…${signed(x1)}, Y ${signed(y0)}…${signed(y1)} mm from the middle. Travel: ${travel}.`]);
      }
    }
    const park = this.carriageOffset(cfg.park_mm[0], cfg.park_mm[1]);
    items.push(inside(park) ? ["ok", "Park position is reachable", `park_mm [${cfg.park_mm}] is ${where(park)}.`]
      : ["", "Park position is past the stops", `park_mm [${cfg.park_mm}] is ${where(park)}. The head parks there for every photo, so on this frame it would hit the stops.`]);
    const [W, Hh] = cfg.workspace_mm, tw = TRAVEL.x[1] - TRAVEL.x[0], th = TRAVEL.y[1] - TRAVEL.y[0];
    const wsOk = inside(this.carriageOffset(0, 0)) && inside(this.carriageOffset(W, Hh));
    items.push(wsOk ? ["ok", "The workspace fits the frame", `workspace_mm [${W}, ${Hh}]; this frame gives about ${tw} × ${th} mm.`]
      : ["", "The configured workspace is bigger than this frame",
         `config/machine.json says ${W} × ${Hh} mm; this frame gives about ${tw} × ${th} mm. If it homes at its front-left stops: ` +
         `workspace_mm [${tw}, ${th}], pancake_center_mm [${-TRAVEL.x[0]}, ${-TRAVEL.y[0]}], park_mm [0, ${th}].`]);
    const [cx, cy] = cfg.pancake_center_mm, mid = this.carriageOffset(cx, cy), rim = d.pan.rim_diameter_mm;
    const panSame = Math.abs(rim - CAD_PAN.rim) < 1 && Math.abs(d.pan.wall_height_mm - CAD_PAN.wall) < 1;
    items.push(["info", "How the two models are lined up",
      `G-code (0, 0) is the nozzle at the front-left stops (home), so the config's pan centre (${cx}, ${cy}) is ` +
      (Math.hypot(...mid) < 1 ? "the middle of the frame, where the CAD reference pan sits. " : `${where(mid)}. `) +
      `The dispenser isn't in the CAD yet, so the nozzle is drawn hanging under the X carriage centre. ` +
      (panSame ? `The simulated pan is the CAD's 10″ reference pan (Ø${CAD_PAN.rim} mm, ${CAD_PAN.wall} mm tall).`
               : `The simulator uses a Ø${Math.round(rim)} mm pan; the CAD reference pan is 10″ (Ø${CAD_PAN.rim} mm).`)]);
    box.innerHTML = items.map(([cls, a, b]) => `<li class="${cls}"><strong>${PB.esc(a)}</strong>${PB.esc(b)}</li>`).join("");
  }
}

// ------------------------------------------------------------ page switching
let mech = null, comb = null, combFailed = false;
function onPage(p) {
  if (p === "mechanics") { mech ||= initMechanics(); mech?.show(); } else mech?.hide();
  if (p === "combined") {
    if (!comb && !combFailed) {
      try { comb = new Combined(); } catch (e) { combFailed = true; webglFailed($("#c-stage"), e); }
    }
    comb?.show();
  } else comb?.hide();
}
document.addEventListener("pb:page", e => onPage(e.detail));
onPage(PB.page);
