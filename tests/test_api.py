import pytest
from fastapi.testclient import TestClient

from tests.helpers import MIDDLE_LINE, wait_for
from traffic import api

SECRET = "rtsp://admin:secret@192.168.1.20/live"


@pytest.fixture
def client(system):
    return TestClient(api.make_app(system))


def add(client, name="North", address=SECRET, **more):
    return client.post("/api/cameras", json={"name": name, "address": address, **more})


def test_password_is_kept_but_never_shown(client, system):
    camera = add(client).json()
    assert camera["address"] == "rtsp://admin:***@192.168.1.20/live"
    changed = client.put(f"/api/cameras/{camera['id']}", json={"name": "South", "address": camera["address"], "setup": MIDDLE_LINE}).json()
    assert (changed["name"], changed["setup"]["line"]) == ("South", [[0, 50], [100, 50]])
    assert system.store.camera(camera["id"])["address"] == SECRET
    for page in ("/api/cameras", "/api/live", "/api/health", "/api/settings", "/api/alerts"):
        assert "secret" not in client.get(page).text


def test_hidden_password_cannot_be_moved_to_another_camera(client):
    number = add(client).json()["id"]
    reply = client.put(f"/api/cameras/{number}", json={"address": "rtsp://admin:***@10.0.0.9/live"})
    assert reply.status_code == 400 and "password" in reply.json()["detail"]


@pytest.mark.parametrize("camera", [
    {"name": "", "address": "0"}, {"name": "North", "address": ""}, {"name": "North", "address": "/etc/passwd"}, {"name": "<b>", "address": "0"},
    {"name": 5, "address": "0"}, {"name": "North", "address": "0", "setup": {"line": 5}}, {"name": "North", "address": "0", "color": "red"},
])
def test_wrong_camera_is_refused(client, camera):
    reply = client.post("/api/cameras", json=camera)
    assert reply.status_code == 400 and isinstance(reply.json()["detail"], str)
    assert client.get("/api/cameras").json() == []


def test_name_is_used_only_once(client):
    add(client)
    assert add(client).status_code == 409
    other = add(client, "South").json()["id"]
    assert client.put(f"/api/cameras/{other}", json={"name": "North"}).status_code == 409


def test_not_more_than_sixteen_cameras(client):
    assert [add(client, f"Camera {number}").status_code for number in range(17)] == [201] * 16 + [409]


def test_camera_can_be_switched_off_and_deleted(client, system):
    number = add(client).json()["id"]
    assert len(client.get("/api/live").json()["cameras"]) == 1
    assert client.put(f"/api/cameras/{number}", json={"active": False}).json()["active"] is False
    assert client.get("/api/live").json()["cameras"] == []
    (system.store.pictures / "alert.jpg").write_bytes(b"x")
    system.store.insert("alerts", camera=number, kind="wrong way", at="2026-12-28 10:00:00", text="", picture="alert.jpg")
    assert client.delete(f"/api/cameras/{number}").json() == {"deleted": number}
    assert list(system.store.pictures.iterdir()) == [] and client.delete(f"/api/cameras/{number}").status_code == 404


def test_alert_is_judged_by_a_person(client, system):
    camera = add(client).json()["id"]
    number = system.store.insert("alerts", camera=camera, kind="wrong way", at="2026-12-28 10:00:00", text="=1+1")
    assert client.patch(f"/api/alerts/{number}", json={"state": "maybe"}).status_code == 400
    assert client.patch("/api/alerts/999", json={"state": "confirmed"}).status_code == 404
    assert client.patch(f"/api/alerts/{number}", json={"state": "confirmed"}).json()["state"] == "confirmed"
    reply = client.get("/api/alerts", params={"state": "confirmed", "kind": "wrong way", "camera": camera}).json()
    assert [alert["camera_name"] for alert in reply["alerts"]] == ["North"] and reply["counts"] == [{"kind": "wrong way", "state": "confirmed", "count": 1}]
    assert client.get("/api/alerts", params={"state": "new"}).json()["alerts"] == []
    assert "'=1+1" in client.get("/api/alerts.csv").text      # Excel must not run it as a formula


def test_history_and_passages(client, system):
    camera = add(client).json()["id"]
    for second in range(3):
        system.store.add_passage(camera, f"2026-12-01 10:00:0{second}", "car", "A to B")
    reply = client.get("/api/history", params={"start": "2026-12-01", "end": "2026-12-01"}).json()
    assert reply["a_to_b"] == 3 and len(reply["rows"]) == 24
    assert "2026-12-01 10:00,3,," in client.get("/api/history.csv", params={"start": "2026-12-01", "end": "2026-12-01"}).text
    first = client.get("/api/passages").json()
    assert len(first) == 3 and client.get("/api/passages", params={"after": first[1]["id"]}).json() == first[2:]
    assert client.get("/api/history", params={"start": "yesterday"}).status_code == 400


def test_settings(client):
    assert client.put("/api/settings", json={"looks": 100}).status_code == 400
    changed = {field["name"]: field["value"] for field in client.put("/api/settings", json={"looks": 10}).json()}
    assert changed["looks"] == 10 and changed["confidence"] == 0.35


def test_live_picture(client):
    number = add(client).json()["id"]
    assert client.get(f"/api/cameras/{number}/picture.jpg").status_code == 409
    assert client.get("/api/live/999.jpg").status_code == 404
    with client:                                   # now the worker runs
        reply = wait_for(lambda: (answer := client.get(f"/api/live/{number}.jpg")).status_code == 200 and answer)
        assert reply.headers["content-type"] == "image/jpeg" and int(reply.headers["x-picture"]) >= 1
        assert client.get("/api/health").json() == {"status": "ok", "problem": "", "lost_cameras": []}


def test_samples(client, monkeypatch, tmp_path):
    (tmp_path / "road.json").write_text('{"title": "My road", "video": "road.mp4", "setup": {}}', encoding="utf-8")
    monkeypatch.setattr(api, "SAMPLES", tmp_path)
    assert client.get("/api/samples").json() == []            # its video is missing
    (tmp_path / "road.mp4").write_bytes(b"x")
    assert client.get("/api/samples").json() == [{"name": "road", "title": "My road"}]
    assert client.post("/api/samples/nothing").status_code == 404


def test_speed_test_without_a_model(client, monkeypatch, tmp_path):
    monkeypatch.setattr("traffic.detector.WEIGHTS", tmp_path)
    assert client.get("/api/speed").json() == {"test": None, "model": {}}
    assert client.post("/api/speed").status_code == 503


def test_only_the_page_of_this_computer_can_change_something(client):
    assert client.put("/api/settings", json={}, headers={"Origin": "https://example.org"}).status_code == 403
    assert client.put("/api/settings", json={}, headers={"Origin": "http://testserver"}).status_code == 200
    assert client.get("/api/live", headers={"Host": "example.org"}).status_code == 400


def test_page_and_its_files(client):
    page = client.get("/").text
    for file in ("style.css", "ui.js", "charts.js", "live.js", "history.js", "alerts.js", "cameras.js", "settings.js", "start.js"):
        assert f"/static/{file}" in page and client.get(f"/static/{file}").status_code == 200
