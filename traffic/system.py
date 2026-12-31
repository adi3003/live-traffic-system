"""The live system: every camera has its own thread, and one worker looks at all of them with one model.

    camera thread ─ newest picture ─┐
    camera thread ─ newest picture ─┼─> worker: motion check -> model -> tracker and rules -> event store
    camera thread ─ newest picture ─┘                                                     └─> page
"""
import statistics
import threading
import time
import traceback
import uuid
from collections import deque

from traffic.addresses import sample_file
from traffic.detector import Detector, choices, measure
from traffic.drawing import as_jpg, draw_alert, draw_live
from traffic.motion import MotionCheck
from traffic.problem import Problem
from traffic.rules import part_to_look_at
from traffic.settings import Settings
from traffic.store import Store, text_time
from traffic.stream import WAITS, Stream, open_source
from traffic.watcher import Watcher

LONGEST_GAP = 5                      # seconds between two looks. After a longer time the road counts as not watched


class Camera:
    """One camera that is open now, with everything we know about its road."""

    def __init__(self, row: dict, stream: Stream):
        self.id, self.name, self.setup, self.stream = row["id"], row["name"], row["setup"], stream
        self.film, self.watcher, self.motion, self.part = 0, None, None, None
        self.found, self.vehicles = [], []         # the last answer of the model, and the vehicles that are on the road now
        self.open_alerts = {}                      # (kind, key) -> number of an alert that is still going on
        self.due = 0.0                             # when the next look should be
        self.looks, self.still = 0, 0              # looks since the start, and how many of them did not need the model
        self.look_times, self.delays = deque(maxlen=60), deque(maxlen=60)
        self.last_look, self.watched = None, 0.0   # seconds that were watched but are not yet in the event store
        self.number, self.view = 0, None           # the newest picture for the page
        self.new_view = threading.Condition()

    def looks_per_second(self) -> float:
        times = list(self.look_times)
        if len(times) < 2 or time.monotonic() - times[-1] > 3:
            return 0.0
        return (len(times) - 1) / max(0.001, times[-1] - times[0])


class System:
    def __init__(self, store: Store, messenger=None, make_detector=Detector, open_it=open_source, waits=WAITS):
        self.store, self.settings, self.messenger = store, Settings(store), messenger
        self.make_detector, self.open_it, self.waits = make_detector, open_it, waits
        self.values = self.settings.values()
        self.cameras: dict[int, Camera] = {}
        self.lock = threading.RLock()              # for the list of cameras and everything that is written about them
        self.model_lock = threading.Lock()         # the speed test uses it to get the processor for itself
        self.detector, self.detector_for = None, None
        self.model_times = deque(maxlen=60)
        self.problem = ""                          # why the worker cannot work now. It is shown on the page
        self.closing = threading.Event()
        self.threads = []

    def start(self):
        self.store.tidy_after_start()
        with self.lock:
            for row in self.store.cameras():
                try:
                    self.open(row)
                except Problem as problem:         # the video of a sample was deleted. The other cameras must still work
                    print(f"{row['name']}: {problem}")
        self.threads = [threading.Thread(target=run, daemon=True, name=name) for name, run in (("worker", self.work), ("housekeeper", self.keep_house))]
        for thread in self.threads:
            thread.start()

    def close(self):
        self.closing.set()
        for thread in self.threads:
            thread.join(10)
        with self.lock:
            for number in list(self.cameras):
                self.close_camera(number)

    # ---------- Cameras. The caller holds the lock ----------

    def open(self, row: dict):
        """Open a camera, or open it again after a change."""
        self.close_camera(row["id"])
        if row["active"]:
            address = row["address"]
            source = sample_file(address) if address.startswith("sample:") else address
            camera = self.cameras[row["id"]] = Camera(row, Stream(source, self.waits, self.open_it))
            camera.stream.start()

    def close_camera(self, number: int):
        camera = self.cameras.pop(number, None)
        if camera:
            camera.stream.close()
            self.save_watched(camera)
            self.end_alerts(camera, time.time())

    def use_settings(self):
        """Take over changed settings. The watchers are made again, because they work with them."""
        with self.lock:
            self.values = self.settings.values()
            for camera in self.cameras.values():
                camera.watcher = None

    # ---------- The worker ----------

    def work(self):
        while not self.closing.is_set():
            camera = self.next_camera()
            if not camera:
                self.closing.wait(0.01)
                continue
            try:
                self.look(camera)
                self.problem = ""
            except Problem as problem:             # for example no model file
                self.problem = str(problem)
                self.closing.wait(2)
            except Exception:                      # one bad picture must not end the work for all cameras
                self.problem = "A look at a camera failed. The window where the program was started shows why."
                traceback.print_exc()
                self.closing.wait(2)

    def next_camera(self) -> Camera | None:
        """The camera that has waited the longest, out of all that have a new picture and are due."""
        now = time.monotonic()
        with self.lock:
            ready = [camera for camera in self.cameras.values() if camera.stream.newest and camera.due <= now]
        return min(ready, key=lambda camera: camera.due, default=None)

    def look(self, camera: Camera):
        camera.due = max(camera.due + 1 / self.values["looks"], time.monotonic())
        picture = camera.stream.take()
        frame = picture.frame
        if picture.film != camera.film or not camera.watcher:
            with self.lock:
                self.begin_film(camera, picture)
        moved = camera.motion.moved(picture.clock, frame)
        if moved or not self.values["skip_still"]:
            camera.found = self.ask_model(frame, camera.part)
        else:
            camera.still += 1                      # nothing has moved, so the last answer is still right
        with self.lock:
            if self.cameras.get(camera.id) is camera and camera.watcher:       # it could have been changed or deleted in the meantime
                self.write_down(camera, picture, camera.watcher.look(picture.clock, camera.found))

    def ask_model(self, frame, part) -> list[dict]:
        wanted = tuple(self.values[name] for name in ("model", "engine", "threads"))
        with self.model_lock:
            if self.detector_for != wanted:
                self.detector, self.detector_for = self.make_detector(*wanted), wanted
                self.model_times.clear()
            began = time.perf_counter()
            found = self.detector.find(frame, part)
            self.model_times.append(1000 * (time.perf_counter() - began))
        return found

    def begin_film(self, camera: Camera, picture):
        """The first picture, or the first one after an interruption. Old tracks would only lead to wrong counts."""
        height, width = picture.frame.shape[:2]
        camera.film, camera.last_look, camera.found = picture.film, None, []
        camera.watcher, camera.motion = Watcher(camera.setup, self.values, width, height), MotionCheck()
        camera.part = part_to_look_at(camera.setup["road"], width, height)
        self.end_alerts(camera, picture.at)

    def write_down(self, camera: Camera, picture, result: dict):
        """Save what happened, and show the picture on the page."""
        at = text_time(picture.at)
        for passage in result["passages"]:
            self.store.add_passage(camera.id, at, passage["type"], passage["direction"])
        for case in result["over"]:
            self.end_alert(camera, case["kind"], case["key"], picture.at - (picture.clock - case["last"]))
        for alert in result["alerts"]:
            self.add_alert(camera, alert["kind"], alert["key"], picture.at, alert["text"], as_jpg(draw_alert(picture.frame, alert["box"], alert["kind"])))
        if camera.last_look is not None and picture.clock - camera.last_look <= LONGEST_GAP:
            camera.watched += picture.clock - camera.last_look
        camera.last_look, camera.vehicles = picture.clock, result["vehicles"]
        camera.looks += 1
        camera.look_times.append(picture.clock)
        camera.delays.append(time.monotonic() - picture.clock)
        with camera.new_view:
            camera.number, camera.view = camera.number + 1, (picture.frame, result["vehicles"])
            camera.new_view.notify_all()

    # ---------- Alerts ----------

    def add_alert(self, camera: Camera, kind: str, key, seconds: float, text: str, picture: bytes | None = None):
        name = ""
        if picture:
            name = f"{uuid.uuid4().hex}.jpg"
            (self.store.pictures / name).write_bytes(picture)
        at = text_time(seconds)
        short = kind == "wrong way"                # this is one moment. The other kinds go on until they are over
        number = self.store.insert("alerts", camera=camera.id, kind=kind, at=at, ended=at if short else "", text=text, picture=name)
        if not short:
            camera.open_alerts[kind, key] = number
        if self.messenger:
            self.messenger.send({"camera": camera.name, "kind": kind, "at": at, "text": text})

    def end_alert(self, camera: Camera, kind: str, key, seconds: float):
        number = camera.open_alerts.pop((kind, key), None)
        if number:
            self.store.run("UPDATE alerts SET ended = ? WHERE id = ?", (text_time(seconds), number))

    def end_alerts(self, camera: Camera, seconds: float):
        for kind, key in list(camera.open_alerts):
            self.end_alert(camera, kind, key, seconds)

    # ---------- The housekeeper: work that is not urgent ----------

    def keep_house(self):
        last_save = last_cleaning = -float("inf")
        while not self.closing.wait(1):
            try:
                self.check_cameras(time.time())
                now = time.monotonic()
                if now - last_save >= 30:
                    last_save = now
                    with self.lock:
                        for camera in self.cameras.values():
                            self.save_watched(camera)
                if now - last_cleaning >= 3600:
                    last_cleaning = now
                    self.store.forget_old(self.values["keep_days"])
            except Exception:                      # for example a full disk. Try again in a second
                traceback.print_exc()

    def check_cameras(self, now: float):
        """A short interruption is normal in a network. Only a camera that stays away is worth an alert."""
        with self.lock:
            for camera in self.cameras.values():
                state, since = camera.stream.state, camera.stream.since
                known = ("camera lost", "") in camera.open_alerts
                if state == "live" and known:
                    self.end_alert(camera, "camera lost", "", since)
                elif state == "lost":
                    camera.vehicles = []
                    if not known and now - since >= self.values["lost_seconds"]:
                        self.end_alerts(camera, since)       # nobody knows how a traffic jam went on after that
                        self.add_alert(camera, "camera lost", "", since, "No pictures come from this camera")

    def save_watched(self, camera: Camera):
        if camera.watched:
            self.store.add_watched(camera.id, text_time(time.time()), camera.watched)
            camera.watched = 0.0

    # ---------- What the page asks for ----------

    def live(self) -> dict:
        """The numbers for the page. They are asked for every second."""
        with self.lock:
            cameras = [self.describe(camera) for camera in self.cameras.values()]
        engine = getattr(self.detector, "engine", "")
        return {"problem": self.problem, "engine": engine, "model": getattr(self.detector, "model", ""), "model_ms": middle_value(self.model_times), "cameras": sorted(cameras, key=lambda camera: camera["name"])}

    @staticmethod
    def describe(camera: Camera) -> dict:
        stream = camera.stream
        return {
            "id": camera.id, "name": camera.name, "state": stream.state, "since": text_time(stream.since),
            "interruptions": max(0, stream.film - 1) if isinstance(stream.source, str) else 0,      # a sample only starts again
            "pictures_per_second": round(stream.pictures_per_second(), 1), "looks_per_second": round(camera.looks_per_second(), 1),
            "looks": camera.looks, "still": camera.still, "delay_ms": middle_value([1000 * delay for delay in camera.delays]),
            "vehicles": len(camera.vehicles), "alerts": sorted({kind for kind, _ in camera.open_alerts}),
        }

    def speed_test(self) -> list[dict]:
        """How fast is every model with every engine on this computer? The cameras wait, or the numbers would be too bad."""
        with self.model_lock:
            return [measure(model, engine, self.values["threads"]) for model, engine in choices()]

    def camera(self, number: int) -> Camera:
        camera = self.cameras.get(number)
        if not camera:
            raise Problem("This camera is not open.", 404)
        return camera

    def live_picture(self, number: int, after: int) -> tuple[int, bytes] | None:
        """The newest picture with boxes. Waits up to a second for one that is newer than picture `after`."""
        camera = self.camera(number)
        with camera.new_view:
            camera.new_view.wait_for(lambda: camera.view and camera.number != after, timeout=1)
            count, view = camera.number, camera.view
        if not view or count == after:
            return None
        return count, as_jpg(draw_live(view[0], camera.setup, view[1], self.values["stopped_seconds"]))

    def plain_picture(self, number: int) -> bytes:
        """The newest picture without boxes, to draw the counting line on it."""
        view = self.camera(number).view
        if not view:
            raise Problem("There is no picture from this camera yet.", 409)
        return as_jpg(view[0])


def middle_value(numbers) -> float | None:
    numbers = list(numbers)
    return round(statistics.median(numbers), 1) if numbers else None
