// Home page: every beat the title fades into another font and the pancake morphs into another shape.
(() => {
  const BEAT_MS = 3600, MORPH_MS = 1100, N = 160;
  // [family, CSS for the face (sized by #homeTitle's --title-size), font shorthand used to check that it loaded]
  const FONTS = [
    ["Pacifico", "font-family: Pacifico, cursive", '66px "Pacifico"'],
    ["Playfair Display", "font: italic 700 var(--title-size) 'Playfair Display', serif", 'italic 700 66px "Playfair Display"'],
    ["Lobster", "font-family: Lobster, cursive", '66px "Lobster"'],
    ["Fredoka", "font-family: Fredoka, sans-serif; font-weight: 600", '600 66px "Fredoka"'],
    ["Great Vibes", "font-family: 'Great Vibes', cursive; font-size: calc(var(--title-size) * 1.18)", '78px "Great Vibes"'],
    ["Abril Fatface", "font-family: 'Abril Fatface', serif", '66px "Abril Fatface"'],
  ];
  // A stylesheet in <head> would hold up the first paint of every page until fonts.googleapis.com answered
  // (a hotspot with no data can hang for many seconds); added from here it doesn't.
  const fontCss = document.createElement("link");
  fontCss.rel = "stylesheet";
  fontCss.href = "https://fonts.googleapis.com/css2?family=Abril+Fatface&family=Fredoka:wght@600&family=Great+Vibes" +
                 "&family=Lobster&family=Pacifico&family=Playfair+Display:ital,wght@1,700&display=swap";
  const fontCssReady = new Promise(done => { fontCss.onload = fontCss.onerror = done; });
  document.head.appendChild(fontCss);
  const home = document.getElementById("page-home"), title = document.getElementById("homeTitle");
  const still = matchMedia("(prefers-reduced-motion: reduce)").matches;

  // ---------------------------------------------------------- team names: two equal copies scroll as one loop;
  // each copy repeats the names until it is at least as wide as the strip, so there is never a gap or a jump
  const team = document.getElementById("team"), strip = team.parentElement;
  const names = [...team.querySelectorAll("li")].map(li => li.textContent.trim()).filter(Boolean);
  const track = document.createElement("div"); track.className = "track";
  team.hidden = true; strip.appendChild(track);
  let builtFor = 0;
  const buildMarquee = () => {
    const w = strip.clientWidth;
    if (!w || w === builtFor || !names.length) return;      // hidden, unchanged, or no names
    builtFor = w; track.textContent = "";
    const copy = document.createElement("span"); copy.className = "copy"; track.appendChild(copy);
    do {
      const row = document.createElement("span"), b = document.createElement("b");
      b.textContent = "Team"; row.append(b, names.join("  ·  ")); copy.appendChild(row);
    } while (copy.offsetWidth < w && copy.children.length < 30);
    track.appendChild(copy.cloneNode(true));
    track.style.animationDuration = `${Math.max(8, copy.offsetWidth / 28)}s`;   // ≈28 px/s at any width
  };
  new ResizeObserver(buildMarquee).observe(strip);

  // ---------------------------------------------------------- pancake outlines, resampled so any two can blend
  const TAU = Math.PI * 2, dense = f => Array.from({length: 720}, (_, i) => f(i / 720 * TAU));
  const star = () => {
    const v = [];
    for (let i = 0; i <= 10; i++) { const a = i / 10 * TAU, r = i % 2 ? 0.48 : 1.08; v.push([Math.sin(a) * r, -Math.cos(a) * r + 0.06]); }
    const out = [];
    for (let i = 0; i < 10; i++) for (let j = 0; j < 72; j++) { const u = j / 72; out.push([v[i][0] + (v[i + 1][0] - v[i][0]) * u, v[i][1] + (v[i + 1][1] - v[i][1]) * u]); }
    return out;
  };
  const resample = P => {                                // N points evenly spaced along the outline
    const L = [0];
    for (let i = 1; i <= P.length; i++) { const a = P[i - 1], b = P[i % P.length]; L.push(L[i - 1] + Math.hypot(b[0] - a[0], b[1] - a[1])); }
    const total = L[L.length - 1], out = [];
    for (let k = 0, j = 0; k < N; k++) {
      const s = k / N * total; while (L[j + 1] < s) j++;
      const a = P[j], b = P[(j + 1) % P.length], u = (s - L[j]) / (L[j + 1] - L[j] || 1);
      out.push([a[0] + (b[0] - a[0]) * u, a[1] + (b[1] - a[1]) * u]);
    }
    return out;
  };
  const SHAPES = [
    dense(t => [Math.sin(t), -Math.cos(t)]),                                                         // circle
    dense(t => [16 * Math.sin(t) ** 3 / 17,
                -(13 * Math.cos(t) - 5 * Math.cos(2 * t) - 2 * Math.cos(3 * t) - Math.cos(4 * t)) / 17 + 0.12]),   // heart
    star(),
    dense(t => { const r = 0.8 + 0.2 * Math.cos(6 * t); return [Math.sin(t) * r, -Math.cos(t) * r]; }),  // flower
  ].map(resample);
  const pan = document.getElementById("homePan"), parts = ["rim", "top", "hi"].map(c => pan.querySelector("." + c));
  const path = (P, s, dy) => "M" + P.map(([x, y]) => `${(x * s).toFixed(3)},${(y * s + dy).toFixed(3)}`).join("L") + "Z";
  const draw = P => { parts[0].setAttribute("d", path(P, 1, 0.08)); parts[1].setAttribute("d", path(P, 1, 0)); parts[2].setAttribute("d", path(P, 0.62, -0.1)); };
  const ease = t => t < .5 ? 4 * t ** 3 : 1 - (-2 * t + 2) ** 3 / 2;
  const morph = (a, b) => {
    const t0 = performance.now();
    const step = now => {
      const e = ease(Math.min(1, (now - t0) / MORPH_MS));
      draw(a.map((p, k) => [p[0] + (b[k][0] - p[0]) * e, p[1] + (b[k][1] - p[1]) * e]));
      if (e < 1) requestAnimationFrame(step);
    };
    requestAnimationFrame(step);
  };
  draw(SHAPES[0]);

  // ---------------------------------------------------------- title faces: only the fonts that actually loaded
  const fallback = title.querySelector(".face");
  let faces = [fallback], shape = 0, face = 0, timer = null;
  const loaded = async spec => { try { return (await document.fonts.load(spec)).some(f => f.status === "loaded"); } catch { return false; } };
  const beat = () => {
    if (faces.length > 1) {
      faces[face].classList.add("out"); face = (face + 1) % faces.length; faces[face].classList.remove("out");
    }
    const a = SHAPES[shape]; shape = (shape + 1) % SHAPES.length; morph(a, SHAPES[shape]);
  };
  const run = on => { clearInterval(timer); timer = on && !still ? setInterval(beat, BEAT_MS) : null; };

  fontCssReady.then(() => Promise.all(FONTS.map(f => loaded(f[2])))).then(ok => {
    const use = FONTS.filter((_, i) => ok[i]);
    if (!use.length) return;                             // offline: keep the fallback face, still
    faces = use.map(([family, css]) => {
      if (family === "Playfair Display") return fallback; // the fallback face is already Playfair
      const d = fallback.cloneNode(true); d.className = "face out"; d.style.cssText = css; title.appendChild(d); return d;
    });
    face = Math.max(0, faces.indexOf(fallback));
    if (face === 0 && faces[0] !== fallback) { fallback.classList.add("out"); faces[0].classList.remove("out"); }
  });
  document.addEventListener("pb:page", e => run(e.detail === "home"));
  run(!home.hidden);
})();
