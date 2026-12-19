import json
import time

import pytest

from pancakebot.config import MachineConfig
from fastapi.testclient import TestClient

import pancakebot.hmi.server as server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)     # don't touch real learned params
    cfg = MachineConfig.load()
    cfg.extruder.stream_fraction = 0.0                    # the robot's stream mode over-fills simulated lines
    return TestClient(server.create_app(cfg), base_url="http://127.0.0.1:8000")


def wait_idle(c, timeout=120):
    t = time.time()
    while c.get("/api/status").json()["busy"]:
        assert time.time() - t < timeout
        time.sleep(0.2)


def test_design_flow(client):
    r = client.post("/api/intent", json={"prompt": "I want a birthday cake for Bob"}).json()
    assert r["spec"]["text_lines"] == ["HAPPY", "BIRTHDAY", "BOB"]
    p = client.post("/api/preview", json=r["spec"]).json()
    assert p["category"] == "mixed" and p["stats"]["strokes"] > 10
    g = client.post("/api/gcode", json=r["spec"])
    assert g.status_code == 200 and "G1" in g.text


def test_run_and_learning(client):
    spec = {"text_lines": ["HI"], "diameter_mm": 100}
    assert client.post("/api/run", json={"spec": spec, "mode": "class"}).json()["ok"]
    assert client.post("/api/run", json={"spec": spec}).status_code == 409        # busy
    wait_idle(client)
    st = client.get("/api/status").json()
    assert st["error"] is None and st["last"]["score"] > 50
    assert client.get("/api/image/overlay.jpg").headers["content-type"] == "image/jpeg"
    L = client.get("/api/learning").json()
    assert L["classes"]["text"]["trials"] == 1
    # a plain pancake has no overlay of its own: the last one's must not stand in for it
    client.post("/api/run", json={"spec": {"diameter_mm": 100}, "mode": "off"})
    wait_idle(client)
    imgs = client.get("/api/status").json()["images"]
    assert "overlay" not in imgs and "camera" in imgs


def test_event_ids_increase(client):
    """The page toasts events newer than the last id it saw; timestamps alone can tie."""
    st = client.app.state.pb
    for _ in range(5):
        st.event({"stage": "x"})
    ids = [e["id"] for e in st.events]
    assert all(b > a for a, b in zip(ids, ids[1:])) and ids[0] >= int(time.time() * 1000) - 5000


def test_upload_rejects_non_images(client):
    r = client.post("/api/upload", files={"file": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 400


def test_bad_hardware_port_falls_back_to_sim(client):
    assert client.post("/api/machine", json={"kind": "hardware", "address": "/dev/nope"}).status_code == 400
    assert client.get("/api/info").json()["machine"]["kind"] == "sim"


def test_the_robot_is_an_arduino_on_usb(client, monkeypatch):
    """No Wi-Fi option any more; with no port given the app looks for the Arduino by its USB id."""
    import serial.tools.list_ports as lp
    monkeypatch.setattr(lp, "comports", lambda: [])          # nothing plugged in
    assert client.post("/api/machine", json={"kind": "wifi", "address": "fluidnc.local"}).status_code == 400
    r = client.post("/api/machine", json={"kind": "usb"})
    assert r.status_code == 400 and "USB port" in r.json()["detail"]
    assert client.get("/api/ports").json() == {"ports": []}
    assert client.get("/api/info").json()["defaults"] == {"port": ""}


def test_connecting_warns_when_the_arduino_settings_differ(client):
    from pancakebot.config import MachineConfig
    from pancakebot.machine import grbl
    from pancakebot.machine.fake_grbl import FakeGrbl
    cfg = MachineConfig.load()
    eeprom = {s.num: s.value for s in grbl.settings(cfg)}
    eeprom[102] = 1000.0                                      # pump steps changed by hand on the robot
    f = FakeGrbl(cfg, network=True, settings=eeprom).start()
    try:
        m = client.post("/api/machine", json={"kind": "hil", "address": f.port}).json()
        assert m["kind"] == "hil" and "$102 (pump steps/unit) is 1000.000" in m["warning"]
    finally:
        client.post("/api/machine", json={"kind": "sim"})
        f.close()


def test_reconnecting_releases_the_port_first(client):
    """The emulator, like a COM port on Windows, serves one connection at a time: connecting
    again to the same port (Connect twice, or Robot -> HIL) must close the old one first."""
    from pancakebot.config import MachineConfig
    from pancakebot.machine.fake_grbl import FakeGrbl
    f = FakeGrbl(MachineConfig.load(), network=True).start()
    try:
        for _ in range(2):
            r = client.post("/api/machine", json={"kind": "hil", "address": f.port})
            assert r.status_code == 200, r.text
        f.close()                                             # unplugged: reconnecting fails
        assert client.post("/api/machine", json={"kind": "hil", "address": f.port}).status_code == 400
        assert client.get("/api/info").json()["machine"]["kind"] == "sim"
    finally:
        client.post("/api/machine", json={"kind": "sim"})
        f.close()


def test_clear_griddle(client):
    client.post("/api/run", json={"spec": {"text_lines": ["HI"], "diameter_mm": 100}, "mode": "off"})
    wait_idle(client)
    assert client.get("/api/status").json()["last"] is not None
    assert client.post("/api/clear", json={}).json() == {"ok": True, "physical": False}
    st = client.get("/api/status").json()
    assert st["last"] is None and st["images"] == []
    assert client.get("/api/image/overlay.jpg").status_code == 404
    machine = client.app.state.pb.machine
    assert not machine.batter.covered.any()            # simulated griddle is empty again


def test_stale_server_is_flagged(client, monkeypatch):
    assert client.get("/api/status").json()["server_stale"] is False
    later = server._code_fingerprint() + 60
    monkeypatch.setattr(server, "_code_fingerprint", lambda: later)     # code edited after start
    assert client.get("/api/status").json()["server_stale"] is True


def test_image_id_cannot_leave_uploads(client, tmp_path):
    import cv2
    import numpy as np
    img = np.full((50, 50, 3), 255, np.uint8)
    cv2.circle(img, (25, 25), 15, (0, 0, 0), -1)
    cv2.imwrite(str(tmp_path / "outside.png"), img)
    for bad in (str(tmp_path / "outside"), "../../outside", "sample_../../x"):
        assert client.post("/api/preview", json={"image_id": bad}).status_code == 422
        assert client.post("/api/intent", json={"prompt": "my logo", "image_id": bad}).status_code == 422


def test_cross_site_requests_refused(client):
    evil = {"Origin": "https://evil.example"}
    assert client.post("/api/calibrate_camera", headers=evil).status_code == 403
    assert client.post("/api/stop", headers=evil).status_code == 403
    assert client.get("/api/info", headers={"Host": "rebind.evil.example"}).status_code == 403   # DNS rebinding
    for host in ("localhost:8000", "192.168.1.20:8000", "pancakebot.local:8000", "[::1]:8000"):
        assert client.get("/api/info", headers={"Host": host}).status_code == 200
    same = {"Origin": "http://127.0.0.1:8000"}
    assert client.post("/api/preview", json={"text_lines": ["HI"]}, headers=same).status_code == 200


def test_freehand_must_stay_on_the_pancake(client):
    far = {"freehand": [[[40, 40], [41, 41]]], "pancake_shape": "none"}
    assert client.post("/api/gcode", json=far).status_code == 422
    nan = client.post("/api/gcode", content='{"freehand": [[[NaN, 0], [0, 0]]]}',
                      headers={"content-type": "application/json"})
    assert nan.status_code == 422 and "finite" in nan.json()["detail"]
    ok = {"freehand": [[[-0.5, 0.0], [0.5, 0.0]]], "pancake_shape": "none"}
    assert client.post("/api/gcode", json=ok).status_code == 200


def test_motion_playback(client):
    """Tab 3 replays the last pancake on the CAD model: motion, dispenser flow and the batter map."""
    assert client.get("/api/motion/last").status_code == 404
    assert client.get("/api/status").json()["motion_id"] is None
    spec = {"text_lines": ["HI"], "diameter_mm": 100}
    planned = client.post("/api/motion/plan", json=spec).json()
    assert planned["source"] == "planned" and planned["batter"] is None and planned["frames"]["q"] is None
    client.post("/api/run", json={"spec": spec, "mode": "off"})
    wait_idle(client)
    mid = client.get("/api/status").json()["motion_id"]
    m = client.get("/api/motion/last").json()
    assert m["source"] == "run" and m["id"] == mid and m["machine"] == "sim"
    f = m["frames"]
    assert len({len(f[k]) for k in ("t", "x", "y", "z", "qc", "q")}) == 1 and len(f["t"]) > 100
    assert all(b >= a for a, b in zip(f["t"], f["t"][1:]))
    assert not m["cfg"]["z_enabled"] and set(f["z"]) == {m["cfg"]["z_draw_mm"]}   # no Z axis: the nozzle is fixed
    assert m["cfg"]["mm3_per_unit"] > 0 and m["cfg"]["capacity_mm3"] > 0      # the rotor and bottle follow machine.json
    assert [L["shade"] for L in m["layers"]] == ["dark", "light"]
    assert all(len(L["stroke_t"]) == L["strokes"] for L in m["layers"])   # every stroke start found
    assert m["batter"]["png"] and m["camera_mm"] is not None
    # the batter map decodes and holds both layers, timed inside the job
    import base64

    import cv2
    import numpy as np
    img = cv2.imdecode(np.frombuffer(base64.b64decode(m["batter"]["png"]), np.uint8), cv2.IMREAD_COLOR)
    assert img.shape[1::-1] == tuple(m["batter"]["size_px"])
    layer = img[..., 0]
    t = (img[..., 2].astype(int) * 256 + img[..., 1]) * m["batter"]["t_step_s"]
    assert set(np.unique(layer)) == {0, 1, 2}
    assert 0 < t[layer > 0].min() and t[layer > 0].max() <= m["duration_s"] + 1
    # clearing the griddle clears the replay
    client.post("/api/clear", json={})
    assert client.get("/api/status").json()["motion_id"] is None
    assert client.get("/api/motion/last").status_code == 404


def test_3d_assets_are_served(client):
    """The 3D tabs work offline: three.js and the CAD model come from this server, as JS modules."""
    for path in ("/static/vendor/three/three.module.min.js", "/static/vendor/three/addons/controls/OrbitControls.js",
                 "/static/vendor/three/addons/loaders/GLTFLoader.js", "/static/vendor/three/addons/utils/BufferGeometryUtils.js",
                 "/static/motion.js"):
        r = client.get(path)
        assert r.status_code == 200 and "javascript" in r.headers["content-type"], path
    r = client.get("/static/models/prototype_nov30.glb")
    assert r.status_code == 200 and r.content[:4] == b"glTF"


def test_motion_from_the_real_robot_falls_back_to_the_plan(cfg):
    """The robot logs no trajectory or batter, so tab 3 replays the planned motion of the job it ran."""
    from pancakebot.design.compose import compose
    from pancakebot.design.spec import DesignSpec
    from pancakebot.hmi.motion import run_motion
    from pancakebot.learning.learner import Learner
    from pancakebot.planner import plan

    class Robot:
        kind = "hardware"

    d, _ = compose(DesignSpec(text_lines=["HI"]), cfg)
    m = run_motion(Robot(), plan(d, cfg, Learner(path=None)), cfg)
    assert m["source"] == "run_planned" and m["machine"] == "hardware"
    assert m["batter"] is None and m["frames"]["q"] is None and len(m["frames"]["t"]) > 10


def test_results_metrics(client):
    client.post("/api/run", json={"spec": {"text_lines": ["HI"], "diameter_mm": 100}, "mode": "class"})
    wait_idle(client)
    last = client.get("/api/status").json()["last"]
    assert 0 < last["line_err_mm"] < 5
    t = client.get("/api/learning").json()["trials"]
    assert len(t) == 1 and t[0]["line_err_mm"] == pytest.approx(last["line_err_mm"], abs=1e-3)
    assert 0.5 < last["line_found"] <= 1 and t[0]["line_found"] == pytest.approx(last["line_found"], abs=1e-3)
    assert t[0]["score"] == pytest.approx(last["score"], abs=0.1) and t[0]["width_err"] is not None


def test_learning_reads_old_history(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)
    (tmp_path / "learned").mkdir()
    (tmp_path / "learned" / "params_sim.json").write_text(json.dumps(
        {"machine": {"offset_mm": [0, 0], "history": [{"t": 0, "offset_meas": None}]}}))
    c = TestClient(server.create_app(), base_url="http://127.0.0.1:8000")
    assert c.get("/api/learning").json()["trials"] == [{"score": None, "line_err_mm": None, "line_found": None,
                                                         "width_err": None}]


def test_pages_served(client):
    html = client.get("/").text
    for i in ("page-home", "page-about", "page-sim", "page-design", "pageTabs", "banner"):
        assert f'id="{i}"' in html, i
    assert "fonts.googleapis.com" in html and "<title>Pancake Decorator</title>" in html
    assert 'id="llmPill"' not in html


def test_page_files_are_revalidated(client):
    """After a code update the browser must not run a cached old app.js/motion.js against the new page."""
    for path in ("/", "/static/app.js", "/static/motion.js", "/static/style.css"):
        assert "no-cache" in client.get(path).headers.get("cache-control", ""), path


def test_home_page(client):
    html = client.get("/").text
    assert 'id="team"' in html and 'id="homeTitle"' in html and "/static/home.js" in html
    assert "© 2026 Pancake Decorator" in html
    assert client.get("/static/home.js").status_code == 200


def test_sim_page(client):
    html = client.get("/").text
    for i in ("c-stage", "preview", "make", "moreMenu", "results", "camImg", "charts"):
        assert f'id="{i}"' in html, i
    for i in ("c-make", "c-fit", "c-img", "thetaTable", "events", "mirror", "plantNote", "view-learn", "view-combined"):
        assert f'id="{i}"' not in html, i
    assert html.count('class="t-fs"') >= 1


def test_lock_strip_served(client):
    html = client.get("/").text
    assert all(f'id="{i}"' in html for i in ("lockStrip", "lockText", "lockBar", "stop", "toast"))
    assert 'id="estop"' not in html


def test_design_page(client):
    html = client.get("/").text
    assert 'id="m-stage"' in html and 'id="m-groups"' in html and 'id="m-parts"' in html
    assert "Mismatches and open items" not in html and "In the project folder" not in html


def test_about_page(client):
    html = client.get("/").text
    assert "How it works" in html and "Using the simulation" in html and "/static/img/robot.png" in html
    r = client.get("/static/img/robot.png")
    assert r.status_code == 200 and r.content[:4] == b"\x89PNG"


def test_dont_learn_pancakes_count_in_results(client):
    """"Don't learn" still makes a pancake: Results must include it (repeatability is measured with learning off)."""
    client.post("/api/run", json={"spec": {"text_lines": ["HI"], "diameter_mm": 100}, "mode": "off"})
    wait_idle(client)
    last = client.get("/api/status").json()["last"]
    t = client.get("/api/learning").json()["trials"]
    assert len(t) == 1 and t[0]["score"] == pytest.approx(last["score"], abs=0.1)
