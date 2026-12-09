"""Operator/customer HMI: a small web app (FastAPI + one static page).

Run:  python -m pancakebot.hmi            (then open http://127.0.0.1:8000)

Survey: 12/18 respondents want to "upload or create designs in an app", so the
app is the primary interface; the LLM "Describe it" box is one way in.
"""
from __future__ import annotations

import ipaddress
import mimetypes
import os
import threading
import time
import traceback
from pathlib import Path
from urllib.parse import urlsplit

# Uploads are decoded with OpenCV. Cap the pixel count before cv2 loads, so a tiny
# file that claims to be a gigapixel image can't eat all the memory.
os.environ.setdefault("OPENCV_IO_MAX_IMAGE_PIXELS", str(50_000_000))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
from fastapi import FastAPI, File, HTTPException, Request, UploadFile  # noqa: E402
from fastapi.exceptions import RequestValidationError  # noqa: E402
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402
from pydantic import BaseModel, Field  # noqa: E402

from ..config import DATA_DIR, MachineConfig  # noqa: E402
from ..design import shapes  # noqa: E402
from ..design.compose import compose, save_upload  # noqa: E402
from ..design.spec import IMAGE_ID_PATTERN, DesignSpec  # noqa: E402
from ..gcode import full_program  # noqa: E402
from ..learning import features as F  # noqa: E402
from ..learning.learner import CLASSES, Learner  # noqa: E402
from ..learning.training import train  # noqa: E402
from ..llm.intent import interpret, llm_configured  # noqa: E402
from .motion import planned_motion, run_motion  # noqa: E402
from ..machine.sim_machine import SimMachine  # noqa: E402
from ..planner import plan  # noqa: E402
from ..runner import Runner  # noqa: E402
from ..sim.plant import PlantTruth  # noqa: E402

STATIC = Path(__file__).parent / "static"
PKG = Path(__file__).resolve().parent.parent

# The 3D views load ES modules, which browsers refuse unless they arrive as JavaScript.
# Windows can map .js to text/plain in the registry, so set the types explicitly.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("model/gltf-binary", ".glb")


def host_allowed(host_header: str, extra: frozenset[str] = frozenset()) -> bool:
    """The app must be addressed by an IP address, localhost, an mDNS name
    (e.g. my-laptop.local) or a name given with --allow-host. This stops DNS rebinding:
    a web page pointing its own domain at this computer to reach the API."""
    try:
        name = (urlsplit("//" + host_header).hostname or "").lower()
    except ValueError:
        return False
    if not name:
        return False
    if name == "localhost" or name.endswith(".local") or name in extra:
        return True
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        return False


def _code_fingerprint() -> float:
    """Newest modification time of the package's Python code. If it moves after
    the server started, the running server is out of date (static files are
    served fresh from disk, so a new button can appear whose endpoint the old
    process doesn't have)."""
    return max(f.stat().st_mtime for f in PKG.rglob("*.py"))


# request bodies (module level so FastAPI can resolve the annotations)
class IntentReq(BaseModel):
    prompt: str = Field(max_length=2000)       # also bounds what one request can cost in LLM tokens
    diameter_mm: float | None = Field(None, allow_inf_nan=False)
    image_id: str | None = Field(None, pattern=IMAGE_ID_PATTERN)


class RunReq(BaseModel):
    spec: DesignSpec
    mode: str = "class"


class TrainReq(BaseModel):
    cls: str = "text"
    trials: int = 5


class MachineReq(BaseModel):
    kind: str = "sim"
    address: str = Field("", max_length=200)
    plant: str = Field("rev_g5", max_length=40)     # simulated dispenser (sim/plant.py presets)


class ResetReq(BaseModel):
    cls: str | None = None


class State:
    def __init__(self, cfg: MachineConfig):
        self.cfg = cfg
        self.lock = threading.Lock()
        self.busy = False
        self.job_thread = None
        self.events: list[dict] = []
        self.event_id = 0
        self.images: dict[str, bytes] = {}
        self.last_summary = None
        self.motion = None              # 3D playback of the last pancake (see hmi/motion.py)
        self.motion_id = 0
        self.machine = None
        self.learner = None
        self.runner = None
        self.error = None
        self.set_machine("sim")

    def set_machine(self, kind: str, address: str = "", plant: str = "rev_g5"):
        """kind: sim | usb (the robot: MKS board over USB + webcam; "hardware" is the same) |
        hil (the real MKS board moves, batter and camera simulated)."""
        cfg = self.cfg
        if kind not in ("sim", "usb", "hardware", "hil"):
            raise ValueError(f"unknown machine '{kind}'")
        new = None
        if kind == "sim":
            new = SimMachine(cfg, PlantTruth.preset(plant))
        else:
            from ..machine.serial_machine import SerialMachine, find_arduino
            address = (address or cfg.gcode.port or find_arduino()).strip()
            if not address:
                raise ValueError("pick the MKS board's USB port (e.g. /dev/cu.usbserial-110 on a Mac, COM3 on Windows)")
            if isinstance(self.machine, SerialMachine):
                # One connection per serial port: Windows refuses a second, and on Mac/Linux two readers
                # would split GRBL's replies. Let go of it first; if connecting fails, simulation is left.
                self._use(SimMachine(cfg, PlantTruth.preset(plant)))
            if kind == "hil":
                from ..machine.hil import HILMachine
                new = HILMachine(cfg, port=address, truth=PlantTruth.preset(plant))
            else:
                new = SerialMachine(cfg, port=address)
            new.connect()
        self._use(new)

    def _use(self, new):
        """Make `new` the connected machine, closing the old one."""
        cfg = self.cfg
        if self.machine is not None:
            try:
                self.machine.close()
            except Exception:
                pass
        self.machine = new
        # Stores are per machine type (sim / hil / hardware), so simulation never edits the robot's
        # learning or camera calibration.
        self.learner = Learner(path=DATA_DIR / "learned" / f"params_{new.kind}.json")
        self.runner = Runner(new, cfg, self.learner,
                             calib_path=DATA_DIR / "calibration" / f"camera_{new.kind}.json")

    def event(self, e: dict):
        # id: increasing, and past any earlier server run's ids, so the page can tell new events from seen ones
        self.event_id = max(self.event_id + 1, int(time.time() * 1000))
        e = dict(e, t=round(time.time(), 2), id=self.event_id)
        self.events.append(e)
        self.events = self.events[-80:]

    def put_image(self, name: str, img: np.ndarray | None, display_flip=False):
        if img is None:
            return
        if display_flip:
            img = np.flipud(img)
        ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, 85])
        if ok:
            self.images[name] = buf.tobytes()


def create_app(cfg: MachineConfig | None = None, allowed_hosts=()) -> FastAPI:
    cfg = cfg or MachineConfig.load()
    st = State(cfg)
    boot_fingerprint = _code_fingerprint()
    app = FastAPI(title="Pancake Bot HMI")
    app.state.pb = st
    extra_hosts = frozenset(h.lower() for h in allowed_hosts)

    @app.middleware("http")
    async def same_site_only(request: Request, call_next):
        """No login, so at least make sure requests come from this app's own page:
        refuse unknown Host names (DNS rebinding) and POSTs sent by other websites
        (cross-site request forgery: e.g. a page that presses 'Calibrate' for you)."""
        host = request.headers.get("host", "")
        if not host_allowed(host, extra_hosts):
            return PlainTextResponse(f"unknown host name '{host}': restart with --allow-host <name> to use it", 403)
        origin = request.headers.get("origin")
        if (request.method not in ("GET", "HEAD", "OPTIONS") and origin is not None
                and urlsplit(origin).netloc.lower() != host.lower()):
            return PlainTextResponse("cross-site request refused", 403)
        resp = await call_next(request)
        if request.url.path == "/" or request.url.path.startswith("/static/"):
            resp.headers["Cache-Control"] = "no-cache"     # re-check (cheap 304s) so an update never mixes old and new files
        return resp

    @app.exception_handler(RequestValidationError)
    async def invalid_request(request: Request, exc: RequestValidationError):
        # A short readable message for the UI. FastAPI's default echoes the input back,
        # which can be huge, and fails outright on NaN (JSON can't encode it).
        msg = "; ".join(f"{'.'.join(map(str, e['loc'][1:]))}: {e['msg']}" for e in exc.errors()[:5])
        return JSONResponse({"detail": msg}, status_code=422)

    def compose_or_400(spec: DesignSpec):
        try:
            return compose(spec, cfg)
        except (FileNotFoundError, ValueError, KeyError) as e:
            raise HTTPException(400, str(e))

    def resolve_image(spec: DesignSpec, image_id: str | None) -> DesignSpec:
        if spec.image_id == "__uploaded__":
            spec = spec.model_copy(update={"image_id": image_id})
        return spec

    def background(fn, *a):
        with st.lock:              # check-and-set atomically: two clicks must never start two jobs
            if st.busy:
                raise HTTPException(409, "machine is busy")
            st.busy = True
        st.error = None

        def wrap():
            try:
                fn(*a)
            except Exception as e:                       # surface errors in the UI
                st.error = f"{type(e).__name__}: {e}"
                st.event({"stage": "error", "message": st.error})
                traceback.print_exc()
            finally:
                st.busy = False

        st.job_thread = threading.Thread(target=wrap, daemon=True)
        st.job_thread.start()

    def on_event(e):
        st.event({k: v for k, v in e.items() if k != "report"})

    def store_result(res):
        st.last_summary = res.meas.summary() | {"title": res.job.design.title, "stats": res.job.stats,
                                                "report": res.report}
        overlays = [v for k, v in res.frames.items() if k.startswith("overlay")]
        if overlays:
            st.put_image("overlay", overlays[-1])
        else:
            st.images.pop("overlay", None)       # a plain pancake: don't show the last one's overlay as its own
        last = [k for k in res.frames if k.startswith("layer")]
        if last:
            st.put_image("camera", res.frames[last[-1]])
        st.put_image("served", res.served)
        try:
            motion = run_motion(st.machine, res.job, cfg, res.pan)
        except Exception:                        # the 3D replay is a nice-to-have; never fail the job
            traceback.print_exc()
            motion = None
        st.motion_id += 1
        st.motion = None if motion is None else motion | {"id": st.motion_id, "score": res.meas.summary()["score"]}

    # ------------------------------------------------------------ static
    @app.get("/")
    def index():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")

    # ------------------------------------------------------------ design
    @app.get("/api/info")
    def info():
        import os
        return {"shapes": shapes.NAMES, "classes": list(CLASSES), "features": list(F.FEATURES),
                "machine": st.machine.status(), "busy": st.busy,
                "llm": llm_configured(),
                "widths": {"line": cfg.line_width_mm, "fill": cfg.fill_width_mm},
                "defaults": {"port": cfg.gcode.port},
                "calibrated": st.runner.calib is not None or cfg.camera.calibration == "markers",
                "limits": {"min_d": cfg.min_diameter_mm, "max_d": cfg.max_diameter_mm, "default_d": cfg.default_diameter_mm}}

    @app.get("/api/shapes")
    def shape_previews():
        out = {}
        for n in shapes.NAMES:
            sh = shapes.get(n)
            out[n] = [{"pts": np.round(p, 3).tolist(), "closed": c} for p, c in sh["outline"] + sh["details"]]
        return out


    @app.post("/api/intent")
    def intent(req: IntentReq):
        spec, source = interpret(req.prompt, has_image=bool(req.image_id), diameter_mm=req.diameter_mm,
                                 d_range=(cfg.min_diameter_mm, cfg.max_diameter_mm))
        spec = resolve_image(spec, req.image_id)
        return {"spec": spec.model_dump(), "source": source}

    @app.post("/api/upload")
    async def upload(file: UploadFile = File(...)):
        data = await file.read()
        if len(data) > 8_000_000:
            raise HTTPException(413, "image too large (8 MB max)")
        try:
            arr = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED)
        except cv2.error:                                  # over OPENCV_IO_MAX_IMAGE_PIXELS
            raise HTTPException(413, "image has too many pixels")
        if arr is None:
            raise HTTPException(400, "not an image")
        ok, png = cv2.imencode(".png", arr)
        return {"image_id": save_upload(png.tobytes(), ".png")}

    @app.post("/api/preview")
    def preview(spec: DesignSpec):
        design, warnings = compose_or_400(spec)
        job = plan(design, cfg, st.learner)
        d = design.to_json()
        d["center_mm"] = list(design.center_mm)
        return {"design": d, "stats": job.stats, "warnings": warnings, "category": design.category}

    @app.post("/api/gcode")
    def gcode(spec: DesignSpec):
        design, _ = compose_or_400(spec)
        job = plan(design, cfg, st.learner)
        try:
            program = full_program(job, cfg)
        except ValueError as e:                            # e.g. outside the workspace
            raise HTTPException(400, str(e))
        return PlainTextResponse("\n".join(program) + "\n",
                                 headers={"Content-Disposition": "attachment; filename=pancake.gcode"})

    # ------------------------------------------------------------ machine

    @app.post("/api/run")
    def run(req: RunReq):
        design, warnings = compose_or_400(req.spec)

        def go():
            st.event({"stage": "start", "title": design.title, "mode": req.mode})
            res = st.runner.run(design, req.mode, on_event=on_event)
            store_result(res)

        background(go)
        return {"ok": True, "warnings": warnings}


    @app.post("/api/train")
    def train_ep(req: TrainReq):
        if req.cls not in ("text", "shape", "logo", "all"):
            raise HTTPException(400, "cls must be text|shape|logo|all")
        n = max(1, min(req.trials, 50))

        def go():
            for c in (["text", "shape", "logo"] if req.cls == "all" else [req.cls]):
                st.event({"stage": "train_start", "cls": c, "trials": n})
                train(st.runner, cfg, c, n, on_event=on_event, on_result=store_result)

        background(go)
        return {"ok": True}

    @app.post("/api/stop")
    def stop():
        st.runner.abort = True
        st.machine.stop()
        st.event({"stage": "stop"})
        return {"ok": True}

    @app.post("/api/calibrate_camera")
    def calibrate_camera():
        def go():
            st.runner.calibrate_camera(on_event=on_event)
            frames = getattr(st.runner, "last_calibration_frames", {})
            st.put_image("camera", frames.get("dots_after"))

        background(go)
        return {"ok": True}

    @app.post("/api/clear")
    def clear():
        """Start from an empty griddle: wipes the simulated batter (sim/HIL) and the
        last result/images. On the real machine someone wipes the griddle by hand."""
        if st.busy:
            raise HTTPException(409, "machine is busy")
        st.machine.new_pancake()
        st.images.clear()
        st.last_summary = None
        st.motion = None
        st.motion_id += 1
        st.events.clear()
        st.event({"stage": "cleared"})
        return {"ok": True, "physical": st.machine.kind == "hardware"}


    @app.get("/api/ports")
    def ports():
        """Serial ports on this laptop, controller-board-like ones first, to fill in the Machine port box."""
        from ..machine.serial_machine import list_ports
        return {"ports": list_ports()}

    @app.post("/api/machine")
    def machine(req: MachineReq):
        if st.busy:
            raise HTTPException(409, "machine is busy")
        try:
            st.set_machine(req.kind, req.address, req.plant)
        except Exception as e:                  # the old machine stays, or simulation if its port was released
            raise HTTPException(400, f"could not connect ({req.kind}): {e}")
        st.event({"stage": "machine", "kind": req.kind})
        return st.machine.status()

    @app.get("/api/status")
    def status():
        return {"busy": st.busy, "events": st.events[-30:], "machine": st.machine.status(),
                "calibrated": st.runner.calib is not None or cfg.camera.calibration == "markers",
                "server_stale": _code_fingerprint() > boot_fingerprint,
                "last": st.last_summary, "error": st.error, "images": list(st.images),
                "motion_id": st.motion_id if st.motion is not None else None}

    @app.get("/api/image/{name}")
    def image(name: str):
        name = name.removesuffix(".jpg")
        if name == "live" and not st.busy:
            try:
                st.put_image("live", st.machine.capture())
            except Exception as e:
                raise HTTPException(503, str(e))
        elif name == "live":
            name = "camera"
        if name not in st.images:
            raise HTTPException(404, "no image yet")
        return Response(st.images[name], media_type="image/jpeg", headers={"Cache-Control": "no-store"})

    # ------------------------------------------------------------ 3D motion playback
    @app.get("/api/motion/last")
    def motion_last():
        if st.motion is None:
            raise HTTPException(404, "no pancake made yet")
        return st.motion

    @app.post("/api/motion/plan")
    def motion_plan(spec: DesignSpec):
        design, _ = compose_or_400(spec)
        job = plan(design, cfg, st.learner)
        try:
            return planned_motion(job, cfg) | {"id": None, "score": None}
        except ValueError as e:                            # e.g. outside the workspace
            raise HTTPException(400, str(e))

    # ------------------------------------------------------------ learning
    @app.get("/api/learning")
    def learning():
        d = st.learner.data
        return {"classes": {c: {"theta": st.learner.theta(c).round(4).tolist(), "trials": v["trials"],
                                "history": [{"score": h["score"], "rms": h.get("class_rms"), "design": h.get("design")}
                                            for h in v["history"]]}
                            for c, v in d["classes"].items()},
                "offset_mm": d["machine"]["offset_mm"], "features": list(F.FEATURES),
                # one entry per pancake, for the Results tiles (older entries have no metrics)
                "trials": [{"score": h.get("score"), "line_err_mm": h.get("line_err_mm"),
                            "line_found": h.get("line_found"), "width_err": h.get("width_err")}
                           for h in d["machine"]["history"][-50:]],
                "repeat_designs": len({k.split(":")[0] for k in d["repeat"]})}


    @app.post("/api/learning/reset")
    def reset(req: ResetReq):
        if req.cls is not None and req.cls not in CLASSES:
            raise HTTPException(400, f"cls must be one of {', '.join(CLASSES)}")
        st.learner.reset(req.cls)
        return {"ok": True}

    return app


def main():
    import argparse
    import uvicorn
    ap = argparse.ArgumentParser(description="Pancake Bot HMI")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8000)
    ap.add_argument("--allow-host", action="append", default=[], metavar="NAME",
                    help="extra host name the app may be opened by (e.g. a Tailscale name). "
                         "IP addresses, localhost and *.local names always work")
    a = ap.parse_args()
    app = create_app(allowed_hosts=a.allow_host)
    shown = "127.0.0.1" if a.host in ("0.0.0.0", "::") else a.host
    print(f"Pancake Bot HMI: open http://{shown}:{a.port}  (Ctrl+C to stop)", flush=True)
    if a.host not in ("127.0.0.1", "localhost", "::1"):
        print("  Listening on the network with no login: anyone who can reach this computer can run the "
              "machine. Use a network you trust.", flush=True)
    uvicorn.run(app, host=a.host, port=a.port, log_level="warning")


if __name__ == "__main__":
    main()
