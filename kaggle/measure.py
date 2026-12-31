"""The measurements. Each function prints how far it is, prints the wrong answers, and returns its numbers."""
import json
import os
import random
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path

import cv2
import numpy as np

import made_road
import road_data
from tools.fake_camera import FakeCamera
from traffic.detector import HEIGHT, VEHICLES, WIDTH, Detector, overlap, read_answer
from traffic.motion import MotionCheck
from traffic.rules import read_setup
from traffic.settings import FIELDS
from traffic.watcher import Watcher

ROOT = Path(__file__).resolve().parent.parent
DEFAULTS = {field.name: field.default for field in FIELDS}
PER_SECOND = 15                      # looks per second of the best case. Slower ones use every second, third, ... of these looks
STEPS = (1, 2, 3, 5, 8, 15)
MISSES_TO_PRINT = 12
misses, problems = [], []


def say(text: str):
    print(text, flush=True)


def miss(source: str, expected, got):
    """Write down a wrong answer, and print the first ones."""
    misses.append({"input": source, "expected": expected, "got": got})
    if len(misses) <= MISSES_TO_PRINT:
        say(f"MISS | input: {source} | expected: {expected} | got: {got}")


def percent(part: float, whole: float) -> float | None:
    return round(100 * part / whole, 1) if whole else None


# ---------- 1. Does the smaller model still find the vehicles? ----------

def compare(found: list[dict], photo: dict) -> dict:
    """Pair the found vehicles with the marked ones. The best score chooses first."""
    left, counts = list(photo["boxes"]), {"found": 0, "right_kind": 0, "wrong": 0}
    for item in found:
        best = max(left, key=lambda mark: overlap(item["box"], mark[1]), default=None)
        if best and overlap(item["box"], best[1]) >= 0.5:
            left.remove(best)
            counts["found"] += 1
            counts["right_kind"] += VEHICLES[best[0]] == item["label"]
        elif not any(mostly_inside(item["box"], crowd) for crowd in photo["crowds"]):
            counts["wrong"] += 1
    return {**counts, "missed": left}


def mostly_inside(box, area) -> bool:
    wide, high = min(box[2], area[2]) - max(box[0], area[0]), min(box[3], area[3]) - max(box[1], area[1])
    return wide > 0 and high > 0 and wide * high > 0.5 * (box[2] - box[0]) * (box[3] - box[1])


def as_found(result) -> list[dict]:
    """The answer of the Ultralytics library in the form of our detector."""
    rows = np.concatenate([result.boxes.xyxy.cpu().numpy(), result.boxes.conf.cpu().numpy()[:, None], result.boxes.cls.cpu().numpy()[:, None]], axis=1)
    return read_answer(rows, 1, 0, 0, result.orig_shape[1], result.orig_shape[0])


def check_photos(count: int) -> dict:
    from ultralytics import YOLO

    photos = road_data.marked_photos(count)
    marked = [box for photo in photos for _, box in photo["boxes"]]

    def is_large(box) -> bool:
        return (box[2] - box[0]) * (box[3] - box[1]) > 32 * 32

    say(f"{len(photos)} photos with {len(marked)} marked vehicles")
    original = YOLO("yolo26s.pt")
    models = {
        "original, up to 640 x 640 (PyTorch)": lambda frame: as_found(original.predict(frame, imgsz=640, conf=0.1, verbose=False)[0]),
        "exact, 640 x 384 (OpenVINO)": Detector("exact", "openvino").find,
        "exact, 640 x 384 (ONNX Runtime)": Detector("exact", "onnxruntime").find,
        "fast, 640 x 384 (OpenVINO, INT8)": Detector("fast", "openvino").find,
    }
    answers = {}
    for name, find in models.items():
        total, large_missed = {"found": 0, "right_kind": 0, "wrong": 0}, 0
        for photo in photos:
            one = compare([item for item in find(cv2.imread(str(photo["path"]))) if item["score"] >= DEFAULTS["confidence"]], photo)
            for key in total:
                total[key] += one[key]
            large_missed += sum(is_large(box) for _, box in one["missed"])
        large = sum(map(is_large, marked))
        answers[name] = {
            "found_percent": percent(total["found"], len(marked)), "large_found_percent": percent(large - large_missed, large),
            "right_kind_percent": percent(total["right_kind"], total["found"]), "answers_that_are_right_percent": percent(total["found"], total["found"] + total["wrong"]),
        }
        say(f"{name}: {answers[name]}")
    return {"photos": len(photos), "vehicles": len(marked), "large_vehicles": sum(map(is_large, marked)), "models": answers}


# ---------- 2. How fast is it? ----------

def check_speed(frames: list) -> dict:
    """The time for one look on the processor, for real pictures. The first 5 looks do not count."""
    import torch
    from ultralytics import YOLO

    def time_of(find) -> dict:
        times = []
        for number, frame in enumerate(frames[:5] + frames):
            began = time.perf_counter()
            find(frame)
            if number >= 5:
                times.append(1000 * (time.perf_counter() - began))
        return {"ms": round(statistics.median(times), 1), "slowest_of_20_ms": round(float(np.percentile(times, 95)), 1)}

    original, answers = YOLO("yolo26s.pt"), {}
    answers["PyTorch, 640 x 640"] = time_of(lambda frame: original.predict(frame, imgsz=640, rect=False, device="cpu", verbose=False))
    answers["PyTorch, 640 x 384"] = time_of(lambda frame: original.predict(frame, imgsz=[HEIGHT, WIDTH], device="cpu", verbose=False))
    for model, engine in (("exact", "onnxruntime"), ("exact", "openvino"), ("fast", "openvino")):
        answers[f"{model}, {engine}"] = time_of(Detector(model, engine).find)
    cores = {}
    for threads in (1, 2, 4):
        if threads <= os.cpu_count():
            cores[threads] = {model: time_of(Detector(model, "openvino", threads).find)["ms"] for model in ("exact", "fast")}
    motion, times = MotionCheck(), []
    for number, frame in enumerate(frames):
        began = time.perf_counter()
        motion.moved(number, frame)
        times.append(1000 * (time.perf_counter() - began))
    for name, value in answers.items():
        say(f"{name}: {value}")
    say(f"with fewer processor cores: {cores}")
    return {"pictures": len(frames), "torch_threads": torch.get_num_threads(), "one_look": answers, "ms_by_cores": cores, "motion_check_ms": round(statistics.median(times), 2)}


# ---------- 3. How many looks per second are needed? ----------

def read_frames(path: Path, per_second: float | None = None):
    """Gives (seconds, frame). With `per_second`, pictures are left out."""
    video = cv2.VideoCapture(str(path))
    speed, number, due = video.get(cv2.CAP_PROP_FPS) or 25, 0, 0.0
    if speed > 120:                  # some WebM files say 1000
        speed = 30
    while True:
        good, frame = video.read()
        if not good:
            break
        seconds = number / speed
        number += 1
        if per_second and seconds + 0.001 < due:
            continue
        due += 1 / per_second if per_second else 0
        yield seconds, frame
    video.release()


def count(looks: list, setup: dict, size: tuple[int, int]) -> list[dict]:
    """Which vehicles cross the line? With the same code as in the live system."""
    watcher, passages = Watcher(read_setup(setup), DEFAULTS, *size), []
    for seconds, found in looks:
        passages += [{"at": seconds, "direction": item["direction"], "type": item["type"]} for item in watcher.look(seconds, found)["passages"]]
    return passages


def match(expected: list[dict], got: list[dict], seconds: float = 1.5) -> tuple[list, list, list]:
    """Pair every vehicle with the closest found one in the same direction. Returns pairs, missed and extra ones."""
    choices = sorted((abs(a["at"] - b["at"]), i, j) for i, a in enumerate(expected) for j, b in enumerate(got) if abs(a["at"] - b["at"]) <= seconds and a["direction"] == b["direction"])
    pairs, used_a, used_b = [], set(), set()
    for _, i, j in choices:
        if i not in used_a and j not in used_b:
            used_a.add(i)
            used_b.add(j)
            pairs.append((expected[i], got[j]))
    return pairs, [a for i, a in enumerate(expected) if i not in used_a], [b for j, b in enumerate(got) if j not in used_b]


def compare_rates(name: str, truth: list[dict], looks: list, setup: dict, size, totals: dict):
    """Count with fewer and fewer looks. Every start (first look, second look, ...) is tried, and the result is the average."""
    for step in STEPS:
        total = totals.setdefault(step, {"vehicles": 0, "found": 0.0, "extra": 0.0, "same_kind": 0.0})
        total["vehicles"] += len(truth)
        for start in range(step):
            pairs, missed, extra = match(truth, count(looks[start::step], setup, size))
            total["found"] += len(pairs) / step
            total["extra"] += len(extra) / step
            total["same_kind"] += sum(a.get("type") == b["type"] for a, b in pairs) / step
            if step == 3 and start == 0:           # 5 looks per second, close to the normal setting
                for one in missed:
                    miss(f"{name} at {one['at']:.1f} s, 5 looks per second", f"{one.get('type', 'car')} {one['direction']}", "not counted")
                for one in extra:
                    miss(f"{name} at {one['at']:.1f} s, 5 looks per second", "nothing", f"{one['type']} {one['direction']}")


def summary(totals: dict, with_kind: bool) -> list[dict]:
    rows = []
    for step, total in totals.items():
        row = {"looks_per_second": round(PER_SECOND / step, 1), "vehicles": total["vehicles"], "found_percent": percent(total["found"], total["vehicles"]), "extra_percent": percent(total["extra"], total["vehicles"])}
        if with_kind:
            row["same_kind_percent"] = percent(total["same_kind"], total["found"])
        rows.append(row)
        say(str(row))
    return rows


def check_rates(quick: bool) -> dict:
    """Real roads: nobody wrote down the true numbers. So the largest model looks at every single picture, and we compare with it.
    Made road: a script made the video, so the true numbers are known."""
    from ultralytics import YOLO

    detector, largest = Detector("exact", "openvino"), YOLO("yolo26x.pt")
    real, made, by_clip = {}, {}, {}
    for name in list(road_data.CLIPS)[:2 if quick else None]:
        path, setup = road_data.clip(name), {"line": road_data.CLIPS[name]["line"]}
        reference, size = [], None
        for seconds, frame in read_frames(path):
            size = frame.shape[1], frame.shape[0]
            reference.append((seconds, as_found(largest.predict(frame, imgsz=1280, conf=0.1, verbose=False)[0])))
        truth = count(reference, setup, size)
        looks = [(seconds, detector.find(frame)) for seconds, frame in read_frames(path, PER_SECOND)]
        by_clip[name] = {"seconds": round(reference[-1][0], 1), "vehicles": len(truth), "licence": road_data.CLIPS[name]["licence"]}
        say(f"{name}: {by_clip[name]}")
        compare_rates(name, truth, looks, setup, size, real)
    say("real roads, compared with the largest model on every picture:")
    answer = {"clips": by_clip, "real_roads": summary(real, True)}
    video = road_data.DATA / "made.webm"
    truth = made_road.make_road(road_data.fetch(road_data.CARS, "cars.mp4"), video, cars_per_lane=5 if quick else 20)
    size = made_road.WIDTH, made_road.HEIGHT
    looks = [(seconds, detector.find(frame)) for seconds, frame in read_frames(video, PER_SECOND)]
    compare_rates("made road", truth, looks, {"line": made_road.SETUP["line"]}, size, made)
    say("made road, compared with the true numbers:")
    return {**answer, "made_road": summary(made, False)}


# ---------- 4. How much work does the motion check save? ----------

def check_motion() -> dict:
    """Count at 6 looks per second with and without the motion check. The numbers of vehicles should stay the same."""
    detector, answers = Detector("exact", "openvino"), {}
    videos = {
        "small street, fixed camera": (road_data.fetch(road_data.CARS, "cars.mp4"), {"line": [[0, 60], [100, 60]]}),
        "L 415, country road": (road_data.clip("L 415, country road"), {"line": road_data.CLIPS["L 415, country road"]["line"]}),
        "A 40 in Germany": (road_data.clip("A 40 in Germany"), {"line": road_data.CLIPS["A 40 in Germany"]["line"]}),
    }
    for name, (path, setup) in videos.items():
        motion, last, always, sometimes, still, size = MotionCheck(), [], [], [], 0, None
        for seconds, frame in read_frames(path, DEFAULTS["looks"]):
            size, found = (frame.shape[1], frame.shape[0]), detector.find(frame)
            if motion.moved(seconds, frame):
                last = found
            else:
                still += 1
            always.append((seconds, found))
            sometimes.append((seconds, last))
        answers[name] = {
            "looks": len(always), "looks_without_model_percent": percent(still, len(always)),
            "vehicles_model_always": len(count(always, setup, size)), "vehicles_with_motion_check": len(count(sometimes, setup, size)),
        }
        say(f"{name}: {answers[name]}")
    return answers


# ---------- 5. The running system with pretend cameras ----------

class App:
    """The real program in its own process. Its event store is in a temporary folder."""

    def __init__(self, port: int = 9303):
        import httpx

        self.port, self.data = port, Path(tempfile.mkdtemp(prefix="live-traffic-"))
        self.client = httpx.Client(base_url=f"http://127.0.0.1:{port}", timeout=300)

    def __enter__(self):
        self.server = subprocess.Popen([sys.executable, "main.py", "--no-browser", "--port", str(self.port)], cwd=ROOT, env={**os.environ, "DATA_DIR": str(self.data)})
        for _ in range(60):
            if self.server.poll() is not None:
                raise RuntimeError("the program stopped while starting. Its error is printed above.")
            try:
                self.client.get("/api/health")
                return self
            except Exception:
                time.sleep(0.5)
        raise RuntimeError("the program did not answer within 30 seconds")

    def __exit__(self, *_):
        self.server.terminate()
        try:
            self.server.wait(20)
        except subprocess.TimeoutExpired:
            self.server.kill()
        self.client.close()
        shutil.rmtree(self.data, ignore_errors=True)

    def ask(self, method: str, path: str, **options):
        reply = self.client.request(method, f"/api/{path}", **options)
        if reply.status_code not in (200, 201):
            raise RuntimeError(f"{method} {path}: {reply.status_code}: {reply.text[:300]}")
        return reply.json()

    def add(self, name: str, address: str, setup: dict | None = None) -> int:
        return self.ask("POST", "cameras", json={"name": name, "address": address, "setup": setup or {}})["id"]

    def live(self) -> dict[int, dict]:
        return {camera["id"]: camera for camera in self.ask("GET", "live")["cameras"]}


BLOCK, BITS = 32, 11                 # the number of a picture is painted into its corner as black and white squares


def paint_number(frame, number: int):
    """One white and one black square, and then the number."""
    for place, white in enumerate([1, 0, *(number >> bit & 1 for bit in range(BITS))]):
        frame[:BLOCK, place * BLOCK:(place + 1) * BLOCK] = 255 if white else 0


def read_number(picture) -> int | None:
    scale = picture.shape[1] / 1280
    values = [int(picture[round(BLOCK / 2 * scale), round((place + 0.5) * BLOCK * scale)].mean()) > 127 for place in range(BITS + 2)]
    return sum(value << bit for bit, value in enumerate(values[2:])) if values[0] and not values[1] else None


def numbered_pictures(path: Path) -> list[bytes]:
    pictures = []
    for number, (_, frame) in enumerate(read_frames(path, 25)):
        frame = cv2.resize(frame, (1280, 720))
        paint_number(frame, number)
        pictures.append(cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
    return pictures


def watch_delay(app: App, camera: FakeCamera, number: int, seconds: float, delays: list):
    """Do what the page does, and compare the number in each picture with the time when the camera sent it."""
    last, end = 0, time.monotonic() + seconds
    while time.monotonic() < end:
        reply = app.client.get(f"/api/live/{number}.jpg", params={"after": last})
        now = time.monotonic()
        if reply.status_code != 200:
            continue
        last = int(reply.headers["X-Picture"])
        place = read_number(cv2.imdecode(np.frombuffer(reply.content, np.uint8), cv2.IMREAD_COLOR))
        if place is None:
            continue
        newest = max(camera.sent)                  # the video plays again and again, so take the last time that this picture was sent
        delays.append(now - camera.sent[newest - (newest - place) % len(camera.pictures)])


def check_live(seconds: float) -> list[dict]:
    """1, 2, 4 and 8 cameras at the same time, each with 25 pictures per second and 1280 x 720."""
    import psutil

    pictures, answers = numbered_pictures(road_data.clip("E18 in Norway")), []
    line = {"line": road_data.CLIPS["E18 in Norway"]["line"]}
    for count_of_cameras in (1, 2, 4, 8):
        cameras = [FakeCamera(pictures, 25).start() for _ in range(count_of_cameras)]
        with App() as app:
            numbers = [app.add(f"Camera {place}", camera.address, line) for place, camera in enumerate(cameras, 1)]
            time.sleep(12)                         # until the model is loaded and all cameras are open
            process, delays = psutil.Process(app.server.pid), []
            process.cpu_percent()
            watchers = [threading.Thread(target=watch_delay, args=(app, camera, number, seconds, delays)) for camera, number in zip(cameras, numbers)]
            for watcher in watchers:
                watcher.start()
            for watcher in watchers:
                watcher.join()
            used, live = process.cpu_percent(), app.live().values()
        for camera in cameras:
            camera.stop()
        looks = [camera["looks_per_second"] for camera in live]
        answers.append({
            "cameras": count_of_cameras, "looks_per_second_and_camera": round(statistics.mean(looks), 1), "looks_per_second_together": round(sum(looks), 1),
            "camera_to_page_ms": round(1000 * statistics.median(delays)) if delays else None, "slowest_of_20_ms": round(1000 * float(np.percentile(delays, 95))) if delays else None,
            "pictures_measured": len(delays), "processor_cores_used": round(used / 100, 1),
        })
        say(str(answers[-1]))
        if len(delays) < 30:
            problems.append(f"live test with {count_of_cameras} cameras: only {len(delays)} pictures came to the page")
    return answers


def check_interruptions(quick: bool) -> dict:
    """Six cameras that get lost again and again. Short interruptions must not give an alert, long ones must give exactly one."""
    pictures = [cv2.imencode(".jpg", cv2.resize(frame, (640, 360)))[1].tobytes() for _, frame in read_frames(road_data.clip("L 415, country road"), 10)]
    cameras, plan = [FakeCamera(pictures, 10).start() for _ in range(6)], [3, 16, 5, 20] if quick else [3, 16, 5, 20, 4, 18]
    waits, expected = [], []
    with App() as app:
        app.ask("PUT", "settings", json={"looks": 2, "lost_seconds": 10})
        numbers = [app.add(f"Camera {place}", camera.address) for place, camera in enumerate(cameras, 1)]
        time.sleep(12)

        def lose_again_and_again(camera: FakeCamera, number: int, seed: int):
            order = plan[:]
            random.Random(seed).shuffle(order)
            for seconds in order:
                before = app.live()[number]["interruptions"]
                gone = time.monotonic()
                camera.lose(seconds)
                expected.append(seconds)
                while app.live()[number]["interruptions"] == before:
                    if time.monotonic() - gone > seconds + 60:
                        problems.append(f"camera {number} did not come back after an interruption of {seconds} seconds")
                        return
                    time.sleep(0.1)
                waits.append(time.monotonic() - gone - seconds)
                time.sleep(5)

        threads = [threading.Thread(target=lose_again_and_again, args=(camera, number, place)) for place, (camera, number) in enumerate(zip(cameras, numbers))]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        time.sleep(3)
        alerts = [alert for alert in app.ask("GET", "alerts")["alerts"] if alert["kind"] == "camera lost"]
    for camera in cameras:
        camera.stop()
    long_ones = sum(seconds > 10 for seconds in expected)
    result = {
        "interruptions": len(expected), "came_back": len(waits), "seconds_until_live_again": {"middle": round(statistics.median(waits), 1), "longest": round(max(waits), 1)} if waits else None,
        "longer_than_10_seconds": long_ones, "alerts": len(alerts), "alerts_with_an_end": sum(bool(alert["ended"]) for alert in alerts),
    }
    say(str(result))
    if len(alerts) != long_ones or len(waits) != len(expected):
        miss("interruptions of a camera", f"{long_ones} alerts for the long ones", f"{len(alerts)} alerts")
    return result


def save_misses(folder: Path):
    (folder / "misses.json").write_text(json.dumps(misses, indent=1), encoding="utf-8")
