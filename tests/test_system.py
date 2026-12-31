"""The whole way from a picture to the event store, with stand-ins for the camera and the model."""
import json
import time
from datetime import datetime

import pytest

from tests.helpers import FakeDetector, FakeSource, add_camera, scripted_camera, wait_for
from traffic.problem import Problem
from traffic.rules import read_setup
from traffic.system import System

TEN = datetime(2026, 12, 28, 10, 0).timestamp()


def drive_through(system, camera, begin: float = 0):
    """A vehicle drives down over the line, 100 pixels per second. The line is at 120."""
    for step in range(12):
        camera.stream.show(begin + step / 10, 60 + 10 * step)
        system.look(camera)


def test_a_vehicle_reaches_the_event_store(system):
    camera = scripted_camera(system, TEN)
    drive_through(system, camera)
    assert system.store.rows("SELECT camera, at, type, direction FROM passages") == [{"camera": camera.id, "at": "2026-12-28 10:00:00", "type": "car", "direction": "A to B"}]
    assert camera.looks == 12 and camera.watched == pytest.approx(1.1)


def test_nothing_moves_so_the_model_is_not_asked(system):
    camera = scripted_camera(system, TEN)
    for step in range(20):
        camera.stream.show(step / 10, 200)
        system.look(camera)
    assert system.detector.asked == 1 and camera.still == 19
    assert [vehicle["stands"] for vehicle in camera.vehicles] == [1.9]         # the vehicle is still known, and its time goes on


def test_standing_vehicle_is_reported_although_the_model_sleeps(system):
    camera = scripted_camera(system, TEN)
    for step in range(50):                         # 25 seconds
        camera.stream.show(step / 2, 200)
        system.look(camera)
    alert = system.store.row("SELECT * FROM alerts")
    assert (alert["kind"], alert["at"], alert["ended"]) == ("stopped vehicle", "2026-12-28 10:00:20", "")
    assert (system.store.pictures / alert["picture"]).read_bytes()[:2] == b"\xff\xd8"         # a JPG file
    assert system.detector.asked < 15              # every two seconds, instead of 50 times


def test_interruption_starts_with_new_tracks(system):
    """The vehicle is above the line, then the camera is away, then a vehicle is below it. Nobody knows if it is the same one."""
    camera = scripted_camera(system, TEN)
    camera.stream.show(0, 60)
    system.look(camera)
    camera.stream.film = 2
    camera.stream.show(0.5, 180)
    system.look(camera)
    assert system.store.rows("SELECT * FROM passages") == [] and system.live()["cameras"][0]["interruptions"] == 1


def test_lost_camera_gives_one_alert_with_begin_and_end(system):
    camera = scripted_camera(system, TEN)
    camera.stream.state, camera.stream.since = "lost", TEN
    for seconds in (5, 9, 10, 11, 60):             # the setting says 10 seconds
        system.check_cameras(TEN + seconds)
    camera.stream.state, camera.stream.since = "live", TEN + 65
    system.check_cameras(TEN + 66)
    assert system.store.rows("SELECT kind, at, ended FROM alerts") == [{"kind": "camera lost", "at": "2026-12-28 10:00:00", "ended": "2026-12-28 10:01:05"}]


def test_short_interruption_is_no_alert(system):
    camera = scripted_camera(system, TEN)
    camera.stream.state, camera.stream.since = "lost", TEN
    system.check_cameras(TEN + 3)
    camera.stream.state = "live"
    system.check_cameras(TEN + 30)
    assert system.store.rows("SELECT * FROM alerts") == []


def test_camera_that_waited_longest_comes_first(system):
    first, second = (scripted_camera(system, TEN, name) for name in ("One", "Two"))
    for camera, due in ((first, 5.0), (second, 3.0)):
        camera.stream.show(0, 100)
        camera.due = due
    assert system.next_camera() is second
    second.stream.take()
    assert system.next_camera() is first           # the other one has no new picture
    first.due = float("inf")
    assert system.next_camera() is None


def test_deleted_camera_writes_nothing_more(system):
    camera = scripted_camera(system, TEN)
    camera.stream.show(0, 100)
    system.look(camera)
    with system.lock:
        system.close_camera(camera.id)
        system.store.run("DELETE FROM cameras")
    camera.stream.show(0.1, 140)
    system.look(camera)                            # this look had already begun when the camera was deleted
    assert camera.looks == 1 and system.store.rows("SELECT * FROM passages") == []


def test_messages_are_sent_without_the_address(store):
    class Messenger:
        messages = []

        def send(self, message):
            self.messages.append(message)

    system = System(store, Messenger(), open_it=lambda source: FakeSource(0), waits=(60,))
    camera = scripted_camera(system, TEN)
    system.add_alert(camera, "camera lost", "", TEN, "No pictures come from this camera")
    assert Messenger.messages == [{"camera": "Test", "kind": "camera lost", "at": "2026-12-28 10:00:00", "text": "No pictures come from this camera"}]
    system.close()


def test_missing_model_is_shown_and_the_program_goes_on(store):
    def no_model(*_):
        raise Problem("The model file is missing.")

    system = System(store, make_detector=no_model, open_it=lambda source: FakeSource(100_000, pause=0.02))
    system.start()
    add_camera(system)
    assert wait_for(lambda: system.live()["problem"]) == "The model file is missing."
    system.close()


def test_running_system_counts_and_finds_its_camera_again(store):
    """Real threads: a film with one vehicle, then the camera is away, then the same film again."""
    films = iter([FakeSource(60, pause=0.02, step=4), FakeSource(0), FakeSource(60, pause=0.02, step=4)])
    system = System(store, make_detector=FakeDetector, open_it=lambda source: next(films, FakeSource(0)), waits=(0.05,))
    system.settings.save({"looks": 30})
    system.use_settings()
    system.start()
    add_camera(system)
    wait_for(lambda: len(store.rows("SELECT * FROM passages")) == 2)
    time.sleep(0.3)
    system.close()
    assert [row["direction"] for row in store.rows("SELECT * FROM passages")] == ["A to B", "A to B"]
    assert store.row("SELECT SUM(vehicles) AS n FROM hours")["n"] == 2


def test_pictures_for_the_page(system):
    camera = scripted_camera(system, TEN)
    with pytest.raises(Problem):
        system.plain_picture(camera.id)
    camera.stream.show(0, 100)
    system.look(camera)
    number, picture = system.live_picture(camera.id, after=0)
    assert number == 1 and picture[:2] == b"\xff\xd8" and system.plain_picture(camera.id)[:2] == b"\xff\xd8"
    assert system.live_picture(camera.id, after=1) is None                    # there is no newer one


def test_a_sample_without_its_video_does_not_stop_the_other_cameras(system):
    for name, address in (("Old sample", "sample:deleted.mp4"), ("North", "rtsp://camera/live")):
        system.store.insert("cameras", name=name, address=address, setup=json.dumps(read_setup({})))
    system.start()
    assert [camera["name"] for camera in system.live()["cameras"]] == ["North"]
