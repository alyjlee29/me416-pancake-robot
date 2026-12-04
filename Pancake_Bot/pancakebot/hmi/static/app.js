// Pancake Bot HMI - vanilla JS, no build step.
const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const api = async (path, body) => {
  const r = await fetch(path, body === undefined ? {} : {method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)});
  if (!r.ok) {
    let m = r.statusText; try { m = (await r.json()).detail || m; } catch {}
    if (r.status === 404 && m === "Not Found")      // page is newer than the running server
      m = "The server doesn't have this feature yet. Restart it (Ctrl+C in its terminal, then .venv/bin/python -m pancakebot.hmi) and reload this page.";
    throw new Error(m);
  }
  return r.headers.get("content-type")?.includes("json") ? r.json() : r.text();
};
const SVGNS = "http://www.w3.org/2000/svg";
const el = (tag, attrs = {}, parent) => { const e = document.createElementNS(SVGNS, tag); for (const k in attrs) e.setAttribute(k, attrs[k]); parent && parent.appendChild(e); return e; };
const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();
// Every non-constant string that goes into innerHTML passes through esc(): titles, LLM
// explanations, error messages and the event log are typed by users (or the LLM) and are
// shown to everyone connected to this machine.
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({"&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"}[c]));

let INFO = null, SHAPES = {}, lastDesign = null, imgTab = "live";
const spec = {text_lines: [], icons: [], image_id: null, logo_filled: true, logo_invert: false,
              freehand: [], pancake_shape: "circle", diameter_mm: 150, explanation: "", title: ""};

// ------------------------------------------------------------ pages
// Home, About, Sim (design + 3D replay + learning) and Design (3D robot, motion.js). The page is in the
// URL hash, so reloads, links and the Back button work; old tab links still land on the right page.
const PAGES = {home: "page-home", about: "page-about", sim: "page-sim", design: "page-design"};
const LEGACY = {learning: "sim", combined: "sim", mechanics: "design"};
let page = "home";
function showPage(name) {
  name = LEGACY[name] || name;
  if (!PAGES[name]) name = "home";
  page = name;
  for (const [k, id] of Object.entries(PAGES)) $("#" + id).hidden = k !== name;
  $("#banner").hidden = name === "home";
  $$("#pageTabs button").forEach(b => b.setAttribute("aria-selected", String(b.dataset.page === name)));
  if (location.hash.slice(1) !== name && (location.hash || name !== "home")) history.replaceState(null, "", "#" + name);
  document.dispatchEvent(new CustomEvent("pb:page", {detail: name}));
}
const go = name => { if (name === page) return; location.hash = name; };     // hashchange -> showPage
$$("#pageTabs button").forEach(b => b.onclick = () => go(b.dataset.page));
document.addEventListener("click", e => { const g = e.target.closest("[data-go]"); if (g) { e.preventDefault(); go(g.dataset.go); } });
window.addEventListener("hashchange", () => showPage(location.hash.slice(1)));

// ------------------------------------------------------------ tabs
function tabs(navId, onSel) {
  $$(`#${navId} button`).forEach(b => b.onclick = () => {
    $$(`#${navId} button`).forEach(x => x.classList.toggle("on", x === b)); onSel(b);
  });
}
tabs("designTabs", b => $$(".tab").forEach(t => t.classList.toggle("on", t.id === "tab-" + b.dataset.tab)));
tabs("imgTabs", b => { imgTab = b.dataset.img; refreshImage(); });

// ------------------------------------------------------------ preview
let previewTimer = null;
function schedulePreview() { clearTimeout(previewTimer); previewTimer = setTimeout(preview, 180); }

async function preview() {
  const hasContent = spec.text_lines.length || spec.icons.length || spec.image_id || spec.freehand.length;
  if (!hasContent && spec.pancake_shape === "circle") { /* still show a plain pancake */ }
  try {
    const r = await api("/api/preview", spec);
    lastDesign = r.design; drawPreview();
    const s = r.stats;
    $("#stats").innerHTML = `<span><b>${Math.round(s.est_time_s / 60 * 10) / 10} min</b>est. time</span>` +
      `<span><b>${s.batter_ml} mL</b>batter</span><span><b>${s.strokes}</b>strokes</span>` +
      `<span><b>${esc(r.category)}</b>art class</span>` + (s.fits_cartridge ? "" : `<span style="color:var(--danger)"><b>refill!</b>more than the bottle holds</span>`);
    $("#warnings").innerHTML = r.warnings.map(w => `<li>${esc(w)}</li>`).join("");
  } catch (e) { $("#warnings").innerHTML = `<li>${esc(e.message)}</li>`; }
}

function drawPreview() {
  const svg = $("#preview"); svg.innerHTML = "";
  if (!lastDesign) return;
  const [cx, cy] = lastDesign.center_mm, R = lastDesign.diameter_mm / 2 + 12;
  svg.setAttribute("viewBox", `${cx - R} ${-cy - R} ${2 * R} ${2 * R}`);
  const mirror = $("#mirror").checked;
  const g = el("g", {transform: mirror ? `translate(${2 * cx},0) scale(-1,-1)` : "scale(1,-1)"}, svg);
  const colors = {dark: css("--dark"), medium: css("--medium"), light: css("--light")};
  const order = ["light", "medium", "dark"];      // served view: details visible on top
  const layers = [...lastDesign.layers].sort((a, b) => order.indexOf(a.shade) - order.indexOf(b.shade));
  for (const layer of layers) for (const s of layer.strokes) {
    const w = s.width || (s.role === "fill" ? INFO.widths.fill : INFO.widths.line);
    const pts = s.pts.map(p => p.join(",")).join(" ");
    el(s.closed ? "polygon" : "polyline", {points: pts, fill: "none", stroke: colors[layer.shade], "stroke-width": w,
      "stroke-linecap": "round", "stroke-linejoin": "round"}, g);
  }
}
$("#mirror").onchange = drawPreview;

// ------------------------------------------------------------ describe (LLM)
$("#interpret").onclick = async () => {
  const b = $("#interpret"); b.disabled = true; b.textContent = "Thinking…";
  try {
    const r = await api("/api/intent", {prompt: $("#prompt").value, diameter_mm: spec.diameter_mm, image_id: spec.image_id});
    Object.assign(spec, r.spec); syncInputs(); schedulePreview();
    $("#intentNote").innerHTML = `${esc(r.spec.explanation)} <span class="pill">${r.source === "claude" ? "Claude" : "offline parser"}</span>`;
  } catch (e) { $("#intentNote").textContent = e.message; }
  b.disabled = false; b.textContent = "Interpret";
};

// ------------------------------------------------------------ text
$$(".tline").forEach(inp => inp.oninput = () => {
  spec.text_lines = $$(".tline").map(x => x.value.toUpperCase()).filter(Boolean); schedulePreview();
});

// ------------------------------------------------------------ shapes
function shapeIcon(name, size = 40) {
  const s = el("svg", {viewBox: "-1.2 -1.2 2.4 2.4"});
  const g = el("g", {transform: "scale(1,-1)"}, s);
  for (const p of SHAPES[name]) el(p.closed ? "polygon" : "polyline", {points: p.pts.map(q => q.join(",")).join(" "),
    fill: "none", stroke: css("--dark"), "stroke-width": 0.13, "stroke-linecap": "round", "stroke-linejoin": "round"}, g);
  return s;
}
function renderIconList() {
  const opt = (vals, cur) => vals.map(v => `<option ${v === cur ? "selected" : ""}>${v}</option>`).join("");
  $("#iconList").innerHTML = spec.icons.map((ic, i) => `<div class="iconrow"><b>${esc(ic.name)}</b>
    <select data-i="${i}" data-k="position">${opt(["center", "top", "bottom", "left", "right", "border"], ic.position)}</select>
    <select data-i="${i}" data-k="size">${opt(["small", "medium", "large"], ic.size)}</select>
    <button class="ghost" data-del="${i}">✕</button></div>`).join("");
  $$("#iconList select").forEach(s => s.onchange = () => { spec.icons[s.dataset.i][s.dataset.k] = s.value; schedulePreview(); });
  $$("#iconList [data-del]").forEach(b => b.onclick = () => { spec.icons.splice(+b.dataset.del, 1); renderIconList(); schedulePreview(); });
}

// ------------------------------------------------------------ logo
$("#file").onchange = async e => {
  const f = e.target.files[0]; if (!f) return;
  const fd = new FormData(); fd.append("file", f);
  const r = await fetch("/api/upload", {method: "POST", body: fd});
  if (!r.ok) { alert("Upload failed"); return; }
  spec.image_id = (await r.json()).image_id;
  $("#logoThumb").src = URL.createObjectURL(f); $("#logoThumb").classList.remove("hidden"); schedulePreview();
};
$("#logoFill").onchange = e => { spec.logo_filled = e.target.checked; schedulePreview(); };
$("#logoInvert").onchange = e => { spec.logo_invert = e.target.checked; schedulePreview(); };
$("#logoRemove").onclick = () => { spec.image_id = null; $("#logoThumb").classList.add("hidden"); $("#file").value = ""; schedulePreview(); };

// ------------------------------------------------------------ freehand draw
(() => {
  const c = $("#drawCanvas"), ctx = c.getContext("2d"); let cur = null;
  const toUnit = e => { const r = c.getBoundingClientRect(); return [((e.clientX - r.left) / r.width) * 2 - 1, 1 - ((e.clientY - r.top) / r.height) * 2]; };
  const redraw = () => {
    ctx.clearRect(0, 0, c.width, c.height); ctx.lineWidth = 7; ctx.lineCap = ctx.lineJoin = "round"; ctx.strokeStyle = css("--dark");
    for (const s of spec.freehand) { ctx.beginPath(); s.forEach(([x, y], i) => { const px = (x + 1) / 2 * c.width, py = (1 - y) / 2 * c.height; i ? ctx.lineTo(px, py) : ctx.moveTo(px, py); }); if (s.length === 1) ctx.lineTo(((s[0][0] + 1) / 2) * c.width + .1, (1 - s[0][1]) / 2 * c.height); ctx.stroke(); }
  };
  c.onpointerdown = e => { c.setPointerCapture(e.pointerId); cur = [toUnit(e)]; spec.freehand.push(cur); redraw(); };
  c.onpointermove = e => { if (!cur) return; const p = toUnit(e), q = cur[cur.length - 1]; if (Math.hypot(p[0] - q[0], p[1] - q[1]) > 0.02 && Math.hypot(...p) < 1) { cur.push(p); redraw(); } };
  c.onpointerup = () => { cur = null; schedulePreview(); };
  $("#drawUndo").onclick = () => { spec.freehand.pop(); redraw(); schedulePreview(); };
  $("#drawClear").onclick = () => { spec.freehand = []; redraw(); schedulePreview(); };
  window.redrawFreehand = redraw;
})();

// ------------------------------------------------------------ size / shape
$("#size").oninput = e => { spec.diameter_mm = +e.target.value; $("#sizeVal").textContent = `${spec.diameter_mm} mm`; schedulePreview(); };
$("#pshape").onchange = e => { spec.pancake_shape = e.target.value; schedulePreview(); };

function syncInputs() {
  $$(".tline").forEach((x, i) => x.value = spec.text_lines[i] || "");
  $("#size").value = spec.diameter_mm; $("#sizeVal").textContent = `${Math.round(spec.diameter_mm)} mm`;
  $("#pshape").value = spec.pancake_shape; renderIconList(); window.redrawFreehand();
}

// ------------------------------------------------------------ run / machine
async function make(mode = $("#mode").value) {
  try { const r = await api("/api/run", {spec, mode}); if (r.warnings?.length) console.log(r.warnings); imgTab = "overlay"; return true; }
  catch (e) { alert(e.message); return false; }
}
$("#make").onclick = () => make();
$("#estop").onclick = () => api("/api/stop", {});
$("#gcode").onclick = async () => {
  const txt = await api("/api/gcode", spec);
  const a = document.createElement("a"); a.href = URL.createObjectURL(new Blob([txt], {type: "text/plain"})); a.download = "pancake.gcode"; a.click();
};
$("#connect").onclick = async () => {
  const b = $("#connect"); b.disabled = true; b.textContent = "Connecting…";
  try {
    const m = await api("/api/machine", {kind: $("#mkind").value, address: $("#port").value});
    if (m.port) $("#port").value = m.port;
    refreshLearning();
    if (m.warning) alert(m.warning);          // e.g. the Arduino's GRBL settings differ from machine.json
  } catch (e) { alert(e.message); }
  b.disabled = false; b.textContent = "Connect";
};
$("#calibrate").onclick = async () => {
  if ($("#mkind").value !== "sim" && $("#mkind").value !== "hil" &&
      !confirm("The machine will pipe 9 small batter dots into the hot pan. Pan in place and batter loaded?")) return;
  try { await api("/api/calibrate_camera", {}); imgTab = "live"; } catch (e) { alert(e.message); }
};
$("#startOver").onclick = () => {
  Object.assign(spec, {text_lines: [], icons: [], image_id: null, logo_filled: true, logo_invert: false, freehand: [],
                       pancake_shape: "circle", diameter_mm: INFO.limits.default_d, explanation: "", title: ""});
  $("#prompt").value = ""; $("#intentNote").innerHTML = "";
  $("#file").value = ""; $("#logoThumb").classList.add("hidden");
  $("#logoFill").checked = true; $("#logoInvert").checked = false;
  syncInputs(); schedulePreview();
};
$("#clearGriddle").onclick = async () => {
  try {
    const r = await api("/api/clear", {});
    if (r.physical) alert("Display cleared. Wipe the real griddle before the next pancake.");
    imgTab = "live"; refreshImage();
  } catch (e) { alert(e.message); }
};
// Serial ports on this laptop for the port box; the Arduino (by its USB id) comes first.
async function listPorts() {
  try {
    const {ports} = await api("/api/ports");
    $("#portList").replaceChildren(...ports.map(p => {
      const o = document.createElement("option"); o.value = p.device;
      o.label = p.arduino ? `${p.description || "Arduino"} (Arduino)` : p.description; return o;
    }));
    return ports;
  } catch { return []; }
}
$("#mkind").onchange = async () => {
  const k = $("#mkind").value;
  $("#plantNote").hidden = k === "usb";                      // a real robot dispenses real batter
  if (k === "sim") { $("#port").value = ""; return; }
  const ports = await listPorts();
  const arduinos = ports.filter(p => p.arduino);
  if (!$("#port").value) $("#port").value = INFO.defaults.port || (arduinos.length === 1 ? arduinos[0].device : "");
};
$("#port").onfocus = listPorts;

function refreshImage() {
  const img = $("#camImg");
  img.onerror = () => { img.removeAttribute("src"); $("#imgNote").textContent = "no image yet"; };
  img.onload = () => $("#imgNote").textContent = "";
  img.src = `/api/image/${imgTab}.jpg?t=${Date.now()}`;
  $$("#imgTabs button").forEach(b => b.classList.toggle("on", b.dataset.img === imgTab));
}

const fmt = (x, d = 2) => x === null || x === undefined ? "–" : (+x).toFixed(d);
let wasBusy = false, shownKind = null;
const PLANT_NAMES = {rev_g5: "Rev G5 pump"};             // simulated dispensers (sim/plant.py presets)
async function poll() {
  try {
    const s = await api("/api/status");
    const m = s.machine;
    // keep the machine dropdown in step with what is actually connected
    const kind = m.kind === "hardware" ? "usb" : m.kind;
    if (kind !== shownKind) {
      shownKind = kind; $("#mkind").value = kind; if (m.port) $("#port").value = m.port;
      $("#plantNote").hidden = kind === "usb";
    }
    $("#machinePill").textContent = `${{sim: "simulation", hil: "HIL", hardware: "robot (Arduino)"}[m.kind] || m.kind}${m.plant ? " · " + (PLANT_NAMES[m.plant] || m.plant.replace(/_/g, " ")) : ""}${m.state ? " · " + m.state : ""}${s.busy ? " · working" : ""}${m.paused ? " · paused at the robot: press Start on it to continue" : ""}${m.warning ? " · GRBL settings differ from machine.json" : ""}`;
    $("#machinePill").parentElement.classList.toggle("busy", s.busy);
    $("#make").disabled = $("#train").disabled = $("#clearGriddle").disabled = s.busy;
    $("#staleBanner").classList.toggle("hidden", !s.server_stale);
    $("#calibrate").disabled = s.busy;
    $("#calNote").textContent = s.calibrated ? "camera calibrated" : "camera not calibrated yet";
    $("#events").innerHTML = s.events.slice().reverse().map(e => {
      let t = e.stage;
      if (e.stage === "drawing") t = `drawing layer ${e.layer + 1} (${e.shade}, ${e.strokes} strokes)`;
      if (e.stage === "planned") t = `planned: ${e.stats.strokes} strokes, ${e.stats.batter_ml} mL`;
      if (e.stage === "done") t = `done - score ${fmt(e.summary.score, 1)}`;
      if (e.stage === "train") t = `train ${e.cls} ${e.trial}/${e.of}: "${e.title}" score ${fmt(e.summary.score, 1)}`;
      if (e.stage === "start") t = `start "${e.title}" (learning: ${e.mode})`;
      if (e.stage === "error") t = `error: ${e.message}`;
      if (["pan", "warning", "calibrating", "calibrated", "cleared"].includes(e.stage) && e.message) t = e.message;
      return `<li class="${e.stage === "error" || e.stage === "warning" ? "err" : ""}">${esc(t)}</li>`;
    }).join("");
    if (!s.last) $("#result").innerHTML = "";
    if (s.last) {
      const L = s.last;
      $("#result").innerHTML = `<div class="score">${fmt(L.score, 0)}</div><div><b>${esc(L.title)}</b></div>
        <div>shape F1 ${fmt(L.detail_f1)} · IoU ${fmt(L.detail_iou)}</div>
        <div>line-width error ${L.width_rel_rmse === null ? "–" : Math.round(L.width_rel_rmse * 100) + "%"} (bias ${L.width_bias === null ? "–" : Math.round(L.width_bias * 100) + "%"})</div>
        <div>position offset ${L.offset_mm ? L.offset_mm.map(v => fmt(v, 1)).join(", ") + " mm" : "–"} · fill holes ${L.fill_holes === null ? "–" : (L.fill_holes * 100).toFixed(1) + "%"}</div>`;
    }
    if (s.busy || wasBusy) refreshImage();
    if (wasBusy && !s.busy) refreshLearning();
    wasBusy = s.busy;
    document.dispatchEvent(new CustomEvent("pb:status", {detail: s}));
  } catch (e) { $("#machinePill").textContent = "server offline"; }
  setTimeout(poll, 1000);
}

// ------------------------------------------------------------ learning dashboard
// One small score-per-pancake chart per art class. onlyTrained: skip classes with no trials (tab 3).
function drawCharts(box, d, onlyTrained = false) {
  box.innerHTML = "";
  const classes = Object.entries(d.classes).filter(([, v]) => !onlyTrained || v.trials > 0);
  if (!classes.length) { box.innerHTML = `<p class="hint">No pancakes made yet.</p>`; return; }
  for (const [cls, v] of classes) {
    const h = v.history.map(x => x.score);
    const div = document.createElement("div"); div.className = "chart";
    const last = h.length ? h[h.length - 1].toFixed(0) : "–", first = h.length ? h[0].toFixed(0) : "–";
    div.innerHTML = `<h3>${esc(cls)}<span>${v.trials} pancakes · ${first} → ${last}</span></h3>`;
    const svg = el("svg", {viewBox: "0 0 200 90", preserveAspectRatio: "none"}, div);
    const Y = v => 84 - (Math.max(40, v) - 40) / 60 * 72;
    for (const y of [50, 75, 100]) { const yy = Y(y);
      el("line", {x1: 0, x2: 200, y1: yy, y2: yy, stroke: css("--line"), "stroke-width": 1, "vector-effect": "non-scaling-stroke"}, svg);
      const t = el("text", {x: 2, y: yy - 2, "font-size": 8, fill: css("--muted")}, svg); t.textContent = y; }
    if (h.length) {
      const n = Math.max(h.length - 1, 1);
      const pts = h.map((s, i) => `${i / n * 180 + 16},${Y(s)}`).join(" ");
      el("polyline", {points: pts, fill: "none", stroke: css("--accent"), "stroke-width": 2, "vector-effect": "non-scaling-stroke"}, svg);
      h.forEach((s, i) => el("circle", {cx: i / n * 180 + 16, cy: Y(s), r: 2.2, fill: css("--accent")}, svg));
    } else { const t = el("text", {x: 100, y: 50, "text-anchor": "middle", "font-size": 10, fill: css("--muted")}, svg); t.textContent = "no trials yet"; }
    box.appendChild(div);
  }
}

async function refreshLearning() {
  const d = await api("/api/learning");
  drawCharts($("#charts"), d);
  document.dispatchEvent(new CustomEvent("pb:learning", {detail: d}));
  const rows = Object.entries(d.classes).map(([c, v]) => `<tr><td>${esc(c)}</td>${v.theta.map(t => `<td>${(+t).toFixed(2)}</td>`).join("")}</tr>`).join("");
  $("#thetaTable").innerHTML = `<table><tr><th>flow model θ</th>${d.features.map(f => `<th>${esc(f)}</th>`).join("")}</tr>${rows}</table>
    <p class="hint">Learned XY registration: ${d.offset_mm.map(v => (+v).toFixed(2)).join(", ")} mm · designs with repeat-mode corrections: ${d.repeat_designs}</p>`;
}
const train = (cls, trials) => api("/api/train", {cls, trials}).catch(e => alert(e.message));
$("#train").onclick = () => train($("#trainCls").value, +$("#trainN").value);
$("#resetLearn").onclick = async () => { if (confirm("Forget everything learned on this machine backend?")) { await api("/api/learning/reset", {}); refreshLearning(); } };

// ------------------------------------------------------------ shared with the 3D tabs (motion.js)
window.pancake = {
  api, esc, css, make, train, drawCharts, refreshLearning,
  get spec() { return spec; },
  get info() { return INFO; },
  get page() { return page; },
  get mode() { return $("#mode").value; },
  set mode(v) { $("#mode").value = v; },
};

// ------------------------------------------------------------ boot
showPage(location.hash.slice(1));
(async () => {
  INFO = await api("/api/info");
  SHAPES = await api("/api/shapes");
  $("#pshape").innerHTML = ["circle", "none", ...INFO.shapes].map(s => `<option value="${esc(s)}">${s === "none" ? "none (decoration only)" : esc(s)}</option>`).join("");
  for (const n of INFO.shapes) {
    const b = document.createElement("button"); b.title = `add ${n}`; b.appendChild(shapeIcon(n));
    const cap = document.createElement("span"); cap.textContent = n; b.appendChild(cap);
    b.onclick = () => { spec.icons.push({name: n, position: spec.text_lines.length ? "top" : "center", size: spec.text_lines.length ? "small" : "large", filled: true}); renderIconList(); schedulePreview(); };
    $("#shapeGrid").appendChild(b);
  }
  syncInputs(); preview(); refreshLearning(); refreshImage(); poll();
  const q = new URLSearchParams(location.search).get("prompt");    // e.g. a QR code at a demo table
  if (q) { showPage("sim"); $("#prompt").value = q; $("#interpret").click(); }
})();
