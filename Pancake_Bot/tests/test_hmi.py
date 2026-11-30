import time

import pytest
from fastapi.testclient import TestClient

import pancakebot.hmi.server as server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    monkeypatch.setattr(server, "DATA_DIR", tmp_path)     # don't touch real learned params
    return TestClient(server.create_app(), base_url="http://127.0.0.1:8000")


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


def test_upload_rejects_non_images(client):
    r = client.post("/api/upload", files={"file": ("x.png", b"not an image", "image/png")})
    assert r.status_code == 400


def test_bad_hardware_port_falls_back_to_sim(client):
    assert client.post("/api/machine", json={"kind": "hardware", "port": "/dev/nope"}).status_code == 400
    assert client.get("/api/info").json()["machine"]["kind"] == "sim"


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
