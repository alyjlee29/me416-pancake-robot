"""Which learning-rate law gets held-out pancakes closest to the design? (offline V1 learner)

Simulation only. Stages laws/pool/repeat study the learner as it was before this study (one
model per class, no pump lead): a method swaps just the class-model update; registration, fills
and history still come from pancakebot.learning.learner.Learner. Stage final runs the production
code that adopted the winner (shared model, sysid warm start, camera width bias, pump lead).
Pancakes are graded on the simulator's own batter (true width) as well as through the camera.

  python scripts/learning_study.py --stage check          # harness self-test (~1 min)
  python scripts/learning_study.py --stage laws           # update laws x learning filters
  python scripts/learning_study.py --stage pool --laws rls_forget,kalman --filter reachable
                                     # + shared model, sysid warm start, camera width calibration
  python scripts/learning_study.py --stage repeat         # repeat-mode learning gain
  python scripts/learning_study.py --stage final          # the production learner + pump lead
  python scripts/learning_study.py --stage report         # tables + plots from saved runs

Each finished run is appended to results/learning_study/<stage>.jsonl, so a stopped study
resumes where it left off. Add --quick for a 1-seed smoke run (saved separately).
"""
from __future__ import annotations

import os

for _v in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "VECLIB_MAXIMUM_THREADS"):
    os.environ.setdefault(_v, "1")          # one core per worker process

import argparse  # noqa: E402
import dataclasses  # noqa: E402
import json  # noqa: E402
import shutil  # noqa: E402
import sys  # noqa: E402
import tempfile  # noqa: E402
import time  # noqa: E402
import traceback  # noqa: E402
from concurrent.futures import ProcessPoolExecutor, as_completed  # noqa: E402
from pathlib import Path  # noqa: E402

import numpy as np  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from pancakebot.config import ROOT, MachineConfig  # noqa: E402
from pancakebot.design.compose import compose  # noqa: E402
from pancakebot.design.spec import DesignSpec, IconSpec  # noqa: E402
from pancakebot.geometry import arclength  # noqa: E402
from pancakebot.learning import features as F  # noqa: E402
from pancakebot.learning.learner import THETA_HI, THETA_LO, Learner, LearnerConfig  # noqa: E402
from pancakebot.learning.sysid import identify, run_step_test, steady_width_mm, step_test_design  # noqa: E402
from pancakebot.learning.training import ensure_sample_logos, training_specs  # noqa: E402
from pancakebot.machine.sim_machine import SimMachine, true_lines  # noqa: E402
from pancakebot.runner import Runner  # noqa: E402
from pancakebot.sim.plant import PlantTruth  # noqa: E402

OUT = ROOT / "results" / "learning_study"
LINE = ("text", "shape", "logo", "freehand")

# ------------------------------------------------------------------ simulated pumps
# name: (preset, overrides, rotor angle carries over between pancakes)
PLANTS = {
    "default": ("rev_g5", {}, True),                                       # today's estimates
    "laggy": ("rev_g5", dict(tau_s=0.6, dead_s=0.2, gain=0.85), True),     # slower than the config's model
    "drifting": ("rev_g5", {}, True),                                      # gain falls over the session
    "rotor_reset": ("rev_g5", {}, False),                                  # today's sim: rotor at 0 every pancake
    "perfect": ("ideal", {}, True),                                        # nothing real to correct
}
DRIFT = (0.95, 0.80)     # pump gain at the first and last training pancake (batter thickening)


class CarryRotorMachine(SimMachine):
    """The real pump's rotor doesn't return to the same angle for each pancake."""

    def new_pancake(self):
        rotor = self.batter.ext_state.get("rotor_mm3", 0.0)
        super().new_pancake()
        self.batter.ext_state["rotor_mm3"] = rotor


def make_machine(cfg, plant, seed):
    preset, kw, carry = PLANTS[plant]
    truth = PlantTruth.preset(preset, seed=seed, **kw)
    return (CarryRotorMachine if carry else SimMachine)(cfg, truth, seed=seed)


def legacy_cfg():
    """The machine as the study found it: no pump lead (stage final turns it on)."""
    cfg = MachineConfig()
    cfg.extruder.start_lead = False
    return cfg


def drift_gain(k, n):
    return DRIFT[0] + (DRIFT[1] - DRIFT[0]) * k / max(n, 1)


# ------------------------------------------------------------------ designs
def held_out(logos):
    """Never trained on (experiment.py trains on its held-out star and cat; this doesn't)."""
    return [DesignSpec(category="text", text_lines=["SEE YOU", "SOON"]),
            DesignSpec(category="text", text_lines=["BEST", "MOM", "EVER!"]),
            DesignSpec(icons=[IconSpec(name="star", size="large")], pancake_shape="circle"),
            DesignSpec(icons=[IconSpec(name="cat", size="large")]),
            DesignSpec(category="logo", image_id=logos[-2]),
            DesignSpec(category="logo", image_id=logos[-1])]


def curriculum(n, logos):
    """n training pancakes rotating text -> shape -> logo, none of them held out."""
    rng = np.random.default_rng(0)
    per = {"text": training_specs("text", n + 2, rng),
           "shape": [s for s in training_specs("shape", n + 4, rng) if s.icons[0].name not in ("star", "cat")],
           "logo": [s for s in training_specs("logo", 3 * n, rng) if s.image_id not in logos[-2:]]}
    return [per[("text", "shape", "logo")[k % 3]][k // 3] for k in range(n)]


# ------------------------------------------------------------------ grading
def err_stats(sms, edge_mm=5.0):
    """Sums of relative width error over valid line samples: all / first / middle / last edge_mm."""
    out = {k: [0.0, 0.0, 0] for k in ("all", "start", "mid", "end")}          # sse, sum, n
    for sm in sms:
        v = sm.valid if sm.role == "line" else np.zeros(0, bool)
        if not v.any():
            continue
        s = arclength(sm.target_pts)
        L = s[-1]
        parts = {"all": v, "start": v & (s < edge_mm), "end": v & (L - s < edge_mm),
                 "mid": v & (s >= edge_mm) & (L - s >= edge_mm)}
        for k, m in parts.items():
            e = sm.rel_err[m]
            out[k][0] += float(np.sum(e ** 2))
            out[k][1] += float(np.sum(e))
            out[k][2] += int(m.sum())
    return out


def pancake(runner, spec, cfg, mode):
    d, _ = compose(spec, cfg)
    res = runner.run(d, mode)
    return {"design": d.title, "category": d.category, "mode": mode, "score": round(res.meas.score, 2),
            "cam": err_stats(res.meas.strokes), "true": err_stats(true_lines(runner.machine, res.job))}


# ------------------------------------------------------------------ update laws for the class model
LAWS = {                                                     # order = chart colour order
    "fixed_0.7": dict(law="fixed", gamma=0.7),               # today's rule
    "fixed_0.3": dict(law="fixed", gamma=0.3),
    "decay": dict(law="decay", gamma=0.7, k0=3.0),           # gamma_k = 0.7 / (1 + k/3)
    "rls": dict(law="rls", rho=1.0),                         # least squares over every pancake so far
    "rls_forget": dict(law="rls", rho=0.9),                  # ... older pancakes fade (memory ~10)
    "kalman": dict(law="kalman"),                            # theta drifts; bias may drift faster
}


class Estimator:
    """Class-model update law. z stacks one 7-vector per group; theta(cls) = sum of its groups'
    vectors. Per-class: one group per class. Shared: a machine group plus small class deltas."""

    def __init__(self, law, pooled=False, gamma=0.7, k0=3.0, lam=0.02, rho=1.0, kappa=10.0,
                 r=2e-3, p0=0.3, q=(0.01, 0.003, 0.003, 0.003, 0.003, 0.003, 0.003)):
        self.law, self.pooled = law, pooled
        self.gamma, self.k0, self.lam, self.rho, self.r = gamma, k0, lam, rho, r
        self.groups = (("shared",) if pooled else ()) + LINE
        self.base = ("shared",) if pooled else LINE          # groups that carry a full theta
        K = F.K
        D = K * len(self.groups)
        pi = np.concatenate([np.full(K, 1.0 if g in self.base else kappa) for g in self.groups])
        self.Pi = np.diag(pi)                                # prior precision pattern (deltas held near 0)
        self.z0 = np.zeros(D)
        self.z = np.zeros(D)
        self.A = np.zeros((D, D))
        self.b = np.zeros(D)
        self.count = {g: 0 for g in self.groups}
        sd0 = np.concatenate([np.full(K, p0 if g in self.base else p0 / 3) for g in self.groups])
        self.P = np.diag(sd0 ** 2)
        qq = np.asarray(q, float)
        self.Q = np.diag(np.concatenate([(qq if g in self.base else 0.3 * qq) ** 2 for g in self.groups]))

    def _blk(self, g):
        i = self.groups.index(g)
        return slice(i * F.K, (i + 1) * F.K)

    def _groups_of(self, cls):
        cls = cls if cls in LINE else "shape"
        return (("shared",) if self.pooled else ()) + (cls,)

    def theta(self, cls):
        th = sum(self.z[self._blk(g)] for g in self._groups_of(cls))
        return np.clip(th, THETA_LO, THETA_HI)

    def warm_bias(self, bias):
        for g in self.base:
            self.z0[self._blk(g).start] = bias
            if self.law == "kalman":
                i = self._blk(g).start
                self.P[i, i] = 0.05 ** 2
        self.z = self.z0.copy()

    def update(self, blocks):
        """blocks: cls -> (Psi [n,K], e [n]) from one pancake, e measured with the current theta applied."""
        n = sum(len(e) for _, e in blocks.values())
        if n == 0:
            return
        X = np.zeros((n, len(self.z)))
        e = np.zeros(n)
        i = 0
        for cls, (psi, ec) in blocks.items():
            for g in self._groups_of(cls):
                X[i:i + len(ec), self._blk(g)] = psi
            e[i:i + len(ec)] = ec
            i += len(ec)
        G, g = X.T @ X / n, X.T @ e / n
        present = {gr for cls in blocks for gr in self._groups_of(cls)}
        if self.law in ("fixed", "decay"):                  # one regularised Newton step per pancake
            dz = -np.linalg.solve(G + self.lam * self.Pi, g)
            gam = np.zeros_like(self.z)
            for gr in self.groups:
                k = self.count[gr]
                gam[self._blk(gr)] = self.gamma if self.law == "fixed" else self.gamma / (1 + k / self.k0)
            self.z += gam * dz
            if not self.pooled:                             # today's learner clips the stored theta
                for gr in self.groups:
                    self.z[self._blk(gr)] = np.clip(self.z[self._blk(gr)], THETA_LO, THETA_HI)
        elif self.law == "rls":                             # min sum_j rho^(k-j) |y_j + X_j z|^2 + lam |z - z0|^2
            y = e - X @ self.z                              # this pancake's error with the learned part removed
            self.A = self.rho * self.A + G
            self.b = self.rho * self.b + X.T @ y / n
            self.z = np.linalg.solve(self.A + self.lam * self.Pi, self.lam * self.Pi @ self.z0 - self.b)
        elif self.law == "kalman":                          # random-walk theta, information-form update
            P = self.P + self.Q
            Pn = np.linalg.inv(np.linalg.inv(P) + G / self.r)
            self.z = self.z - Pn @ g / self.r
            self.P = Pn
        else:
            raise ValueError(self.law)
        for gr in present:
            self.count[gr] += 1


class StudyLearner(Learner):
    """Learner whose line-class model comes from an Estimator; everything else is the production code."""

    def __init__(self, est: Estimator, filt: str = "today", cam_offset_mm: float = 0.0):
        super().__init__(path=None, cfg=LearnerConfig(shared=False))
        self.est, self.filt, self.cam_offset_mm = est, filt, cam_offset_mm

    def theta(self, cls):
        return super().theta(cls) if cls == "fill" else self.est.theta(cls)

    def _blocks(self, job, meas):
        """Same regression rows as Learner.update_from_trial; 'reachable' also drops the samples flow
        can't change: the first v * dead_time + w/2 mm (dead time + start cap) and the end cap."""
        rows: dict = {}
        for sm in meas.strokes:
            if sm.role != "line" or sm.valid.sum() < 2:
                continue
            phi, t, v = F.features(sm.cmd_pts, sm.speed, job.accel)
            psi = F.lag_response(phi, t, v, self.nominal_tau_s, self.nominal_dead_s)
            psi = F.smooth_along(psi, self.cfg.ds_line, sm.width * 0.5)
            ok = sm.valid.copy()
            if self.filt == "reachable":
                s = arclength(sm.target_pts)
                ok &= (s >= sm.speed * self.nominal_dead_s + sm.width / 2) & (s[-1] - s >= sm.width / 2)
            if ok.sum() < 2:
                continue
            P, E = rows.setdefault(sm.cls, ([], []))
            P.append(psi[ok])
            E.append(sm.rel_err[ok] - self.cam_offset_mm / sm.width)     # camera width calibration (camcal)
        return {c: (np.vstack(P), np.concatenate(E)) for c, (P, E) in rows.items()}

    def update_from_trial(self, job, meas, mode="class", design_title="", record=True):
        blocks = self._blocks(job, meas) if mode == "class" else {}
        report = super().update_from_trial(job, meas, mode, design_title, record)   # offset, fills, history
        if blocks:
            self.est.update(blocks)
        return report


def make_learner(method, cam_offset_mm=0.0):
    """'baseline' and 'fixed_0.7/today' are the production Learner; else
    '<law>/<filter>[/shared][/warm][/camcal]'. camcal subtracts the camera's known width over-read."""
    if method in ("baseline", "fixed_0.7/today"):
        return Learner(path=None, cfg=LearnerConfig(shared=False))
    parts = method.split("/")
    return StudyLearner(Estimator(pooled="shared" in parts, **LAWS[parts[0]]), parts[1],
                        cam_offset_mm if "camcal" in parts else 0.0)


def camera_offset_mm(base_path, width_mm):
    """How much wider the camera reads lines than the simulated batter, from the untrained runs. On the
    robot this is the one-time caliper check: draw lines, cook, measure, compare with the camera."""
    rows = [row for rec in load(base_path) for row in rec["evals"][0]["rows"]]
    mean = lambda src: sum(r[src]["all"][1] for r in rows) / sum(r[src]["all"][2] for r in rows)  # noqa: E731
    return (mean("cam") - mean("true")) * width_mm


class RepeatLearner(Learner):
    """Production repeat-mode learner with a gain schedule L_k = L / (1 + k/k0) and an optional lead of tau + dead."""

    def __init__(self, L=0.6, k0=None, lead_dead=False):
        super().__init__(path=None)
        self.L0, self.k0, self.lead_dead, self.k = L, k0, lead_dead, 0

    def update_from_trial(self, job, meas, mode="class", design_title="", record=True):
        self.cfg.repeat_L = self.L0 / (1 + self.k / self.k0) if self.k0 else self.L0
        tau = self.nominal_tau_s
        if self.lead_dead:
            self.nominal_tau_s = tau + self.nominal_dead_s       # only the repeat lead reads it in this mode
        try:
            return super().update_from_trial(job, meas, mode, design_title, record)
        finally:
            self.nominal_tau_s = tau
            self.k += 1


REPEAT = {"L0.6 (today)": dict(L=0.6), "L0.3": dict(L=0.3), "decay": dict(L=0.6, k0=2.0),
          "lead tau+dead": dict(L=0.6, lead_dead=True)}


# ------------------------------------------------------------------ runs (one per worker process)
def _worker_init():
    import cv2
    cv2.setNumThreads(1)


FINAL = ("new/lead/sysidcal", "new/lead/cal", "new/nolead/cal")
FINAL_LABELS = {"fixed_0.7/today": "before (today)", "fixed_0.7/today/shared/warm/camcal": "study winner (harness)",
                "new/lead/sysidcal": "production: lead + caliper check",
                "new/lead/cal": "production: lead + 0.35 mm bias", "new/nolead/cal": "production: no lead + 0.35 mm bias"}


def class_run(job):
    """One learning session. method 'new/<lead|nolead>/<cal|sysidcal>' = the production learner, warm-started by
    the step test; cal = camera bias from the untrained runs (job camcal_mm), sysidcal = from the step test's
    straight lines against the simulator's calipers (the --caliper procedure)."""
    parts = job["method"].split("/")
    new = parts[0] == "new"
    cfg = MachineConfig() if new else legacy_cfg()
    if new:
        cfg.extruder.start_lead = parts[1] == "lead"
    logos = ensure_sample_logos()
    tmp = Path(tempfile.mkdtemp(prefix="pb_study_"))
    try:
        m = make_machine(cfg, job["plant"], job["seed"])
        cam = job.get("camcal_mm", 0.0) if "camcal" in parts else 0.0
        learner = Learner(path=None) if new else make_learner(job["method"], cam)
        r = Runner(m, cfg, learner, calib_path=tmp / "cal.json")
        n, every = job["n"], job["every"]
        drifting = job["plant"] == "drifting"
        rec = dict(job, evals=[], train=[])

        def evaluate(k):
            if drifting:
                m.truth.gain = drift_gain(k, n)
            rec["evals"].append({"k": k, "rows": [pancake(r, s, cfg, "off") for s in held_out(logos)]})

        warm = "warm" in parts
        if new:                                             # the sysid procedure, then configure as the Runner does
            if drifting:
                m.truth.gain = drift_gain(0, n)
            if parts[2] == "cal":
                cfg.camera.width_bias_mm = job["camcal_mm"]
            res = run_step_test(m, cfg, tmp / "cal.json")
            over = 0.0
            if parts[2] == "sysidcal":
                over = steady_width_mm(res.meas.strokes) - steady_width_mm(true_lines(m, res.job))
                cfg.camera.width_bias_mm = over
            cfg.extruder.steady_width_ratio = identify(res.meas, cfg)["steady_width_ratio"] - over / cfg.line_width_mm
            learner.configure(cfg)
            rec["sysid_ratio"], rec["width_bias_mm"] = cfg.extruder.steady_width_ratio, cfg.camera.width_bias_mm
        elif warm:                                          # one sysid pancake seeds the bias
            if drifting:
                m.truth.gain = drift_gain(0, n)
            res = r.run(step_test_design(cfg), "off")
            ratio = identify(res.meas, cfg)["steady_width_ratio"] - cam / cfg.line_width_mm
            learner.est.warm_bias(1.0 / ratio - 1.0)
            rec["sysid_ratio"] = ratio
        if job["method"] == "baseline" or warm or new:
            evaluate(0)
        if job["method"] != "baseline":
            for k, spec in enumerate(curriculum(n, logos)):
                if drifting:
                    m.truth.gain = drift_gain(k, n)
                rec["train"].append(pancake(r, spec, cfg, "class"))
                if (k + 1) % every == 0:
                    evaluate(k + 1)
        rec["theta"] = {c: np.round(learner.theta(c), 3).tolist() for c in LINE[:3]}
        return rec
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def repeat_run(job):
    cfg = legacy_cfg()
    logos = ensure_sample_logos()
    tmp = Path(tempfile.mkdtemp(prefix="pb_study_"))
    try:
        m = make_machine(cfg, job["plant"], job["seed"])
        r = Runner(m, cfg, RepeatLearner(**REPEAT[job["method"]]), calib_path=tmp / "cal.json")
        spec = DesignSpec(category="logo", image_id=logos[1])
        return dict(job, rows=[pancake(r, spec, cfg, "repeat") for _ in range(job["n"])])
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def run_key(j):
    return f'{j["method"]}|{j["plant"]}|{j["seed"]}|{j["n"]}'


def run_all(path: Path, jobs, fn, workers):
    done = {run_key(json.loads(line)) for line in path.read_text().splitlines()} if path.exists() else set()
    todo = [j for j in jobs if run_key(j) not in done]
    print(f"{path.name}: {len(todo)} runs to do, {len(jobs) - len(todo)} already saved, {workers} workers", flush=True)
    if not todo:
        return
    path.parent.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    with ProcessPoolExecutor(workers, initializer=_worker_init) as ex, path.open("a") as f:
        futs = {ex.submit(fn, j): j for j in todo}
        for i, fu in enumerate(as_completed(futs), 1):
            j = futs[fu]
            try:
                rec = fu.result()
            except Exception:                               # keep the others going; this run stays to-do
                print(f"FAILED {run_key(j)}\n{traceback.format_exc()}", flush=True)
                continue
            f.write(json.dumps(rec) + "\n")
            f.flush()
            el = time.time() - t0
            print(f"[{el / 60:5.1f} min, ~{el / i * (len(todo) - i) / 60:4.0f} min left] {i}/{len(todo)} {run_key(j)}",
                  flush=True)


# ------------------------------------------------------------------ summaries
def pooled(rows, part="all", src="true"):
    sse = sum(r[src][part][0] for r in rows)
    tot = sum(r[src][part][1] for r in rows)
    n = sum(r[src][part][2] for r in rows)
    return (np.sqrt(sse / n), tot / n) if n else (np.nan, np.nan)


def load(path):
    return [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []


def class_curves(recs, baseline_recs):
    """method -> plant -> seed -> {k: metrics} (k = 0 from the baseline runs unless the method made its own)."""
    base = {(b["plant"], b["seed"]): b["evals"][0]["rows"] for b in baseline_recs}
    out: dict = {}
    for rec in recs:
        evs = {e["k"]: e["rows"] for e in rec["evals"]}
        if 0 not in evs and (rec["plant"], rec["seed"]) in base:
            evs[0] = base[(rec["plant"], rec["seed"])]
        out.setdefault(rec["method"], {}).setdefault(rec["plant"], {})[rec["seed"]] = {
            k: {"true": pooled(rows)[0], "bias": pooled(rows)[1], "start": pooled(rows, "start")[0],
                "mid": pooled(rows, "mid")[0], "end": pooled(rows, "end")[0], "cam": pooled(rows, src="cam")[0]}
            for k, rows in sorted(evs.items())}
    return out


def pct(x):
    return "–" if x is None or not np.isfinite(x) else f"{100 * x:.1f}"


def class_table(curves, plants, n, title):
    today = curves.get("fixed_0.7/today", {})
    rows = []
    for meth, by_plant in curves.items():
        fin = {p: [s[n]["true"] for s in by_plant.get(p, {}).values() if n in s] for p in plants}
        if not all(fin.values()):
            continue
        diffs = [s[n]["true"] - today[p][seed][n]["true"] for p in plants for seed, s in by_plant[p].items()
                 if seed in today.get(p, {}) and n in today[p][seed]]
        early = [s[min(s, key=lambda k: (k == 0, k))]["true"] for p in plants for s in by_plant[p].values()]
        parts = {q: np.mean([s[n][q] for p in plants for s in by_plant[p].values()]) for q in ("start", "mid", "end", "bias", "cam")}
        rows.append((np.mean([np.mean(v) for v in fin.values()]), meth, fin, diffs, np.mean(early), parts))
    rows.sort(key=lambda r: r[0])
    base0 = [s[0]["true"] for p in plants for s in today.get(p, {}).values() if 0 in s]
    lines = [f"## {title}", "",
             f"Held-out true width error (RMS, % of target width) after {n} training pancakes; mean over seeds. "
             f"Untrained: {pct(np.mean(base0)) if base0 else '–'}%. "
             "'vs today' = paired difference from today's learner, same plant and seed (negative = better).", "",
             "| Method | " + " | ".join(plants) + " | Mean | vs today (wins) | At first check | Start 5 mm | Mid | End 5 mm | Bias | Camera says |",
             "|---|" + "---|" * (len(plants) + 8)]
    for mean, meth, fin, diffs, early, parts in rows:
        wins = sum(d < 0 for d in diffs)
        lines.append(f"| {meth} | " + " | ".join(pct(np.mean(fin[p])) for p in plants) + f" | **{pct(mean)}** | "
                     f"{100 * np.mean(diffs):+.1f} ({wins}/{len(diffs)}) | {pct(early)} | {pct(parts['start'])} | "
                     f"{pct(parts['mid'])} | {pct(parts['end'])} | {100 * parts['bias']:+.1f} | {pct(parts['cam'])} |")
    return lines


def repeat_table(recs):
    agg: dict = {}
    for rec in recs:
        rows = rec["rows"]
        first, last = pooled(rows[:1]), pooled(rows[-3:])
        agg.setdefault(rec["method"], {}).setdefault(rec["plant"], []).append(
            (first[0], last[0], pooled(rows[:1], src="cam")[0], pooled(rows[-3:], src="cam")[0]))
    plants = sorted({p for v in agg.values() for p in v})
    lines = ["## Repeat mode (one logo drawn again and again)", "",
             "True width error (RMS %) on pancake 1 -> mean of the last 3; camera's view in brackets. "
             "On the perfect dispenser any change is the learner chasing measurement artifacts.", "",
             "| Variant | " + " | ".join(plants) + " |", "|---|" + "---|" * len(plants)]
    for meth, by in agg.items():
        cells = []
        for p in plants:
            v = np.array(by.get(p, [[np.nan] * 4]))
            cells.append(f"{pct(v[:, 0].mean())} -> **{pct(v[:, 1].mean())}** ({pct(v[:, 2].mean())} -> {pct(v[:, 3].mean())})")
        lines.append(f"| {meth} | " + " | ".join(cells) + " |")
    return lines


# ------------------------------------------------------------------ plots (validated categorical palette, light)
COLORS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
INK, MUTED, GRID = "#1f1f1f", "#6b6b6b", "#e6e6e6"


def _axes_style(ax):
    ax.grid(axis="y", color=GRID, lw=0.8)
    ax.set_axisbelow(True)
    for s in ("top", "right"):
        ax.spines[s].set_visible(False)
    for s in ("left", "bottom"):
        ax.spines[s].set_color(MUTED)
    ax.tick_params(colors=MUTED, labelsize=8)


def plot_grid(series, rows, cols, path, title, xlabel, ylabel):
    """series[(row, col)] = [(label, colour_index, xs, ys)]; one small multiple per (row, col)."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(len(rows), len(cols), figsize=(4.2 * len(cols), 3.0 * len(rows) + 0.9),
                             sharey=True, squeeze=False)
    handles = {}
    for i, rname in enumerate(rows):
        for j, cname in enumerate(cols):
            ax = axes[i][j]
            _axes_style(ax)
            for label, ci, xs, ys in series.get((rname, cname), []):
                (h,) = ax.plot(xs, 100 * np.asarray(ys), "-o", color=COLORS[ci % len(COLORS)], lw=2, ms=4.5,
                               markeredgecolor="white", markeredgewidth=0.8, label=label)
                handles.setdefault(label, h)
            ax.xaxis.set_major_locator(matplotlib.ticker.MaxNLocator(integer=True))
            ax.set_title(f"{cname}" + (f" · {rname}" if len(rows) > 1 else ""), fontsize=10, color=INK, loc="left")
            if i == len(rows) - 1:
                ax.set_xlabel(xlabel, fontsize=9, color=MUTED)
            if j == 0:
                ax.set_ylabel(ylabel, fontsize=9, color=MUTED)
    fig.legend(handles.values(), handles.keys(), loc="lower center", ncol=min(len(handles), 6), frameon=False,
               fontsize=8.5, labelcolor=INK)
    fig.suptitle(title, fontsize=11, color=INK, x=0.01, ha="left")
    fig.tight_layout(rect=(0, 0.07, 1, 0.95))
    fig.savefig(path, dpi=150, facecolor="white")
    plt.close(fig)


TITLES = {"laws": "Stage 1: update laws x learning filters",
          "pool": "Stage 2: shared machine model, sysid warm start, camera width calibration"}
POOL_VARIANTS = ("shared", "shared/warm", "camcal", "shared/warm/camcal")
POOL_LABELS = ("per-class",) + tuple(v.replace("/", "+") for v in POOL_VARIANTS)       # chart colour order


def _method_order(meth):
    law, rest = meth.split("/")[0], "/".join(meth.split("/")[1:])
    return (rest != "today", list(LAWS).index(law), rest)


def report_class(stage, path, base_path, plants, n, ref_path=None):
    """laws: one row per filter, colour = law. pool: one panel row, colour = method; today's
    learner (from ref_path) is listed in the table as the reference."""
    recs, base = load(path), load(base_path)
    if not recs:
        return []
    bases = {"/".join(m.split("/")[:2]) for m in {r["method"] for r in recs}}
    ref = [r for r in load(ref_path) if r["method"] == "fixed_0.7/today" or r["method"] in bases] if ref_path else []
    curves = class_curves(recs, base)
    ref_curves = class_curves(ref, base)
    lines = class_table({**ref_curves, **curves}, plants, n, TITLES[stage])
    if stage == "pool":                                     # plot the per-class runs next to their variants
        curves = {**{m: c for m, c in ref_curves.items() if m in bases}, **curves}
    series = {}
    for meth in sorted(curves, key=_method_order):
        parts = meth.split("/")
        law, rest = parts[0], "/".join(parts[1:])
        if stage == "laws":
            row, colour, label = f"filter: {rest}", list(LAWS).index(law), law
        else:
            label = "+".join(parts[2:]) or "per-class"
            row, colour = f"law: {law}", POOL_LABELS.index(label)
        for p in plants:
            seeds = list(curves[meth].get(p, {}).values())
            if not seeds:
                continue
            ks = sorted(set.intersection(*[set(s) for s in seeds]))
            series.setdefault((row, p), []).append((label, colour, ks, [np.mean([s[k]["true"] for s in seeds]) for k in ks]))
    rows = list(dict.fromkeys(r for r, _ in series))
    plot_grid(series, rows, plants, OUT / f"{path.stem}.png",
              "Held-out pancakes: true line-width error as the robot learns (simulated, mean of seeds)",
              "training pancakes", "true width error (% RMS)")
    return lines


def report_final(base_path, plants, n, suffix):
    """The production learner against today's learner and the harness's version of the winner."""
    recs = load(OUT / f"final{suffix}.jsonl")
    if not recs:
        return []
    base = load(base_path)
    ref = [r for r in load(OUT / f"laws{suffix}.jsonl") if r["method"] == "fixed_0.7/today"]
    ref += [r for r in load(OUT / f"pool{suffix}.jsonl") if r["method"] == "fixed_0.7/today/shared/warm/camcal"]
    curves = {**class_curves(ref, base), **class_curves(recs, base)}
    lines = class_table(curves, plants, n, "Stage 3: the production code (shared model, warm start, camera bias, "
                                           "pump lead)")
    biases = [r["width_bias_mm"] for r in recs if r["method"] == "new/lead/sysidcal"]
    if biases:
        lines += ["", f"The caliper procedure (step test against the simulator's batter) measured a camera bias of "
                      f"{np.mean(biases):.2f} mm (range {min(biases):.2f}-{max(biases):.2f}); the untrained designs "
                      f"say {recs[0]['camcal_mm']:.2f} mm."]
    series = {}
    for ci, meth in enumerate(FINAL_LABELS):
        for p in plants:
            seeds = list(curves.get(meth, {}).get(p, {}).values())
            if seeds:
                ks = sorted(set.intersection(*[set(x) for x in seeds]))
                series.setdefault(("final", p), []).append(
                    (FINAL_LABELS[meth], ci, ks, [np.mean([x[k]["true"] for x in seeds]) for k in ks]))
    plot_grid(series, ["final"], plants, OUT / f"final{suffix}.png",
              "Held-out pancakes: true line-width error, production code vs before (simulated, mean of seeds)",
              "training pancakes", "true width error (% RMS)")
    return lines


def report_repeat(path):
    recs = load(path)
    if not recs:
        return []
    meths = list(REPEAT)
    plants = sorted({r["plant"] for r in recs})
    series = {}
    for src, rname in (("true", "true width"), ("cam", "camera's view")):
        for p in plants:
            for mi, meth in enumerate(meths):
                runs = [r["rows"] for r in recs if r["plant"] == p and r["method"] == meth]
                if runs:
                    ys = [np.mean([pooled([rows[i]], src=src)[0] for rows in runs]) for i in range(len(runs[0]))]
                    series.setdefault((rname, p), []).append((meth, mi, list(range(1, len(ys) + 1)), ys))
    plot_grid(series, ["true width", "camera's view"], plants, OUT / f"{path.stem}.png",
              "Repeat mode: the same logo again and again (simulated, mean of seeds)", "pancake #", "width error (% RMS)")
    return repeat_table(recs)


# ------------------------------------------------------------------ self-test
def check():
    """The harness must reproduce the production learner exactly, and the true-width grader must read low
    on a perfect dispenser."""
    cfg = legacy_cfg()
    tmp = Path(tempfile.mkdtemp(prefix="pb_study_"))
    try:
        specs = [DesignSpec(category="text", text_lines=["HELLO", "WORLD"]),
                 DesignSpec(icons=[IconSpec(name="heart", size="large")])]
        a = Runner(make_machine(cfg, "default", 1), cfg, make_learner("baseline"), calib_path=tmp / "a.json")
        b = Runner(make_machine(cfg, "default", 1), cfg, StudyLearner(Estimator("fixed", gamma=0.7)),
                   calib_path=tmp / "b.json")
        t0 = time.time()
        for s in specs:
            pancake(a, s, cfg, "class")
            pancake(b, s, cfg, "class")
        per = (time.time() - t0) / (2 * len(specs))
        for c in ("text", "shape"):
            ta, tb = a.learner.theta(c), b.learner.theta(c)
            assert np.allclose(ta, tb, atol=1e-9), f"{c}: production {ta} != harness {tb}"
        print(f"harness fixed-0.7 == production learner: OK ({per:.1f} s per pancake)")
        p = Runner(make_machine(cfg, "perfect", 1), cfg, Learner(path=None), calib_path=tmp / "p.json")
        row = pancake(p, specs[1], cfg, "off")
        print(f"perfect dispenser, heart: true width error {pct(pooled([row])[0])}% (mid-stroke {pct(pooled([row], 'mid')[0])}%), "
              f"camera {pct(pooled([row], src='cam')[0])}%")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# ------------------------------------------------------------------ main
def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--stage", required=True, choices=("check", "laws", "pool", "repeat", "final", "report"))
    ap.add_argument("--plants", default="default,laggy,drifting")
    ap.add_argument("--seeds", type=int, default=3)
    ap.add_argument("--train", type=int, default=18, help="training pancakes per run")
    ap.add_argument("--every", type=int, default=6, help="held-out check every N training pancakes")
    ap.add_argument("--repeats", type=int, default=10)
    ap.add_argument("--laws", default="rls_forget,kalman", help="pool stage: laws to try with a shared model")
    ap.add_argument("--filter", default="reachable", choices=("today", "reachable"), help="pool stage filter")
    ap.add_argument("--workers", type=int, default=max(1, min(6, (os.cpu_count() or 2) - 2)))
    ap.add_argument("--quick", action="store_true", help="1 seed, default plant, 6 pancakes (saved separately)")
    a = ap.parse_args()
    if a.stage == "check":
        return check()
    plants = a.plants.split(",")
    seeds = list(range(1, a.seeds + 1))
    n, every, suffix = a.train, a.every, ""
    if a.quick:
        plants, seeds, n, every, suffix = ["default"], [1], 6, 3, "_quick"
    for p in plants:
        if p not in PLANTS:
            sys.exit(f"unknown plant {p}: use {', '.join(PLANTS)}")
    OUT.mkdir(parents=True, exist_ok=True)
    base_path = OUT / f"baseline{suffix}.jsonl"
    job = lambda method, p, s: {"method": method, "plant": p, "seed": s, "n": n, "every": every}  # noqa: E731

    if a.stage in ("laws", "pool", "final"):
        run_all(base_path, [job("baseline", p, s) for p in plants for s in seeds], class_run, a.workers)
        if a.stage == "laws":
            methods, cam = [f"{law}/{f}" for f in ("today", "reachable") for law in LAWS], 0.0
        else:
            methods = list(FINAL) if a.stage == "final" else \
                [f"{law}/{a.filter}/{v}" for law in a.laws.split(",") for v in POOL_VARIANTS]
            cam = camera_offset_mm(base_path, MachineConfig().line_width_mm)
            print(f"camera reads lines {cam:.2f} mm wider than the batter (untrained runs)")
        run_all(OUT / f"{a.stage}{suffix}.jsonl",
                [dict(job(m, p, s), camcal_mm=cam) for m in methods for p in plants for s in seeds], class_run, a.workers)
    elif a.stage == "repeat":
        rp = ["default", "rotor_reset", "perfect"] if not a.quick else ["default"]
        run_all(OUT / f"repeat{suffix}.jsonl",
                [dict(job(m, p, s), n=a.repeats if not a.quick else 4) for m in REPEAT for p in rp for s in seeds[:2]],
                repeat_run, a.workers)

    lines = ["# Learning-rate study (simulation)", "",
             "Made by `scripts/learning_study.py`. Plants: default = rev_g5 estimates with the rotor angle carried "
             "between pancakes; laggy = tau 0.6 s, dead 0.2 s, gain 0.85 (config still assumes 0.3/0.13); "
             f"drifting = gain {DRIFT[0]} -> {DRIFT[1]} over the session. True width = measured on the simulator's "
             "batter, not through the camera.", ""]
    lines += report_class("laws", OUT / f"laws{suffix}.jsonl", base_path, plants, n) + [""]
    lines += report_class("pool", OUT / f"pool{suffix}.jsonl", base_path, plants, n,
                          ref_path=OUT / f"laws{suffix}.jsonl") + [""]
    lines += report_repeat(OUT / f"repeat{suffix}.jsonl") + [""]
    lines += report_final(base_path, plants, n, suffix)
    (OUT / f"summary{suffix}.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))
    print(f"\nwrote {OUT}")


if __name__ == "__main__":
    main()
