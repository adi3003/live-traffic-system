"""Stand-ins for the camera and the model, so that no test needs a video, a network or a model file.

The trick: the brightness of a picture says where the vehicle is. A picture with the brightness 120 shows a vehicle
whose wheels are 120 pixels below the top. The stand-in for the model reads that brightness.
"""
import json
import time

import numpy as np

from traffic.rules import read_setup
from traffic.stream import Picture

WIDTH, HEIGHT = 320, 240
MIDDLE_LINE = {"line": [[0, 50], [100, 50]]}     # 120 pixels below the top


def picture(brightness: int):
    return np.full((HEIGHT, WIDTH, 3), brightness, np.uint8)


def car(x: float, y: float, wide: float = 60, high: float = 40, label: str = "car", score: float = 0.9) -> dict:
    """A vehicle whose wheels are at x, y."""
    return {"label": label, "score": score, "box": [x - wide / 2, y - high, x + wide / 2, y]}


class FakeDetector:
    """Stands in for traffic.detector.Detector."""

    def __init__(self, model: str, engine: str, threads: int):
        self.model, self.engine, self.asked = model, "fake", 0

    def find(self, frame, part=None) -> list[dict]:
        self.asked += 1
        brightness = int(frame[0, 0, 0])
        return [car(160, brightness)] if brightness else []


class FakeSource:
    """Stands in for cv2.VideoCapture. It gives some pictures and then breaks."""

    def __init__(self, count: int, per_second: float = 0, pause: float = 0, step: int = 0):
        self.count, self.per_second, self.pause, self.step, self.number, self.released = count, per_second, pause, step, 0, False

    def get(self, _):
        return self.per_second

    def read(self):
        if self.number == self.count:
            return False, None
        time.sleep(self.pause)
        self.number += 1
        return True, picture(min(255, self.number * self.step))

    def release(self):
        self.released = True


class ScriptedStream:
    """A camera whose pictures come from the test one by one, so nothing has to wait."""

    source = "rtsp://camera/live"

    def __init__(self, begin: float):
        self.begin, self.state, self.since, self.film, self.newest = begin, "live", begin, 1, None

    def show(self, seconds: float, brightness: int):
        self.newest = Picture(self.film, self.begin + seconds, seconds, picture(brightness))

    def take(self):
        newest, self.newest = self.newest, None
        return newest

    def pictures_per_second(self) -> float:
        return 25.0

    def close(self):
        pass


def add_camera(system, name: str = "Test", setup: dict | None = None, address: str = "rtsp://camera/live") -> int:
    """Save a camera and open it."""
    number = system.store.insert("cameras", name=name, address=address, setup=json.dumps(read_setup(setup or MIDDLE_LINE)))
    with system.lock:
        system.open(system.store.camera(number))
    return number


def scripted_camera(system, begin: float, name: str = "Test", setup: dict | None = None):
    """A camera with a ScriptedStream."""
    camera = system.cameras[add_camera(system, name, setup)]
    camera.stream.close()
    camera.stream = ScriptedStream(begin)
    return camera


def wait_for(question, seconds: float = 8):
    """Wait until the question is answered with something that is true, and return it."""
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if answer := question():
            return answer
        time.sleep(0.02)
    raise AssertionError("This did not happen in time.")
