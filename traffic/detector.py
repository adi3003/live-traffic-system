"""Find vehicles with YOLO26s on a normal processor. PyTorch is not needed here: only OpenVINO or ONNX Runtime.

The model was saved with a fixed picture size of 640 x 384. Camera pictures are wide (16:9), so this fits them,
and it needs only 60% of the work of the usual 640 x 640.
"""
import json
import os
import statistics
import time
from pathlib import Path

import cv2
import numpy as np

from traffic.problem import Problem

WEIGHTS = Path(__file__).resolve().parent.parent / "weights"
MODELS = {"exact": "yolo26s-640x384.onnx", "fast": "yolo26s-640x384-int8.xml"}      # fast: calculated with whole numbers (INT8), OpenVINO only
ENGINES = ("openvino", "onnxruntime")
WIDTH, HEIGHT = 640, 384
VEHICLES = {1: "bicycle", 2: "car", 3: "motorcycle", 5: "bus", 7: "truck"}          # class numbers of COCO
WEAKEST = 0.1                        # weaker answers are nearly always wrong. The tracker decides about the weak ones above it
SAME = 0.7                           # two boxes that share this much are one vehicle, for example found as car and as truck


def fit(frame) -> tuple[np.ndarray, float, float, float]:
    """Make the picture fit into 640 x 384 without stretching it. The rest is filled with grey, as in the training."""
    height, width = frame.shape[:2]
    scale = min(WIDTH / width, HEIGHT / height)
    small = cv2.resize(frame, (round(width * scale), round(height * scale)), interpolation=cv2.INTER_LINEAR)
    left, top = (WIDTH - small.shape[1]) // 2, (HEIGHT - small.shape[0]) // 2
    canvas = np.full((HEIGHT, WIDTH, 3), 114, np.uint8)
    canvas[top:top + small.shape[0], left:left + small.shape[1]] = small
    # OpenCV has blue first, the model was trained with red first. It wants colour, row, column and numbers from 0 to 1.
    colours = canvas[:, :, ::-1].transpose(2, 0, 1)[None]
    return np.ascontiguousarray(colours, np.float32) / 255, scale, left, top


def overlap(a, b) -> float:
    """The shared area of two boxes, divided by the area that they cover together (IoU)."""
    wide, high = min(a[2], b[2]) - max(a[0], b[0]), min(a[3], b[3]) - max(a[1], b[1])
    if wide <= 0 or high <= 0:
        return 0.0
    both = wide * high
    return both / ((a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - both)


def read_answer(rows: np.ndarray, scale: float, left: float, top: float, width: int, height: int) -> list[dict]:
    """Turn the numbers of the model (left, top, right, bottom, score, class) into vehicles with boxes in the camera picture."""
    found = []
    for x1, y1, x2, y2, score, number in rows[np.argsort(-rows[:, 4])].tolist():
        if score < WEAKEST:
            break
        if int(number) not in VEHICLES:
            continue
        xs, ys = [min(width, max(0, (x - left) / scale)) for x in (x1, x2)], [min(height, max(0, (y - top) / scale)) for y in (y1, y2)]
        box = [xs[0], ys[0], xs[1], ys[1]]
        if box[2] - box[0] < 2 or box[3] - box[1] < 2 or any(overlap(box, other["box"]) > SAME for other in found):
            continue                 # the better answer for the same vehicle is already in the list
        found.append({"label": VEHICLES[int(number)], "score": round(score, 3), "box": [round(value, 1) for value in box]})
    return found


def choices() -> list[tuple[str, str]]:
    """Every pair of model and engine that can work on this computer, the usually fastest first."""
    import importlib.util

    ready = [engine for engine in ENGINES if importlib.util.find_spec(engine)]
    return [(model, engine) for model in ("fast", "exact") for engine in ready if (WEIGHTS / MODELS[model]).exists() and (model == "exact" or engine == "openvino")]


class Detector:
    def __init__(self, model: str = "exact", engine: str = "auto", threads: int = 0):
        """`threads` limits how many processor cores are used. 0 lets the engine decide."""
        ready = choices()
        fitting = [pair for pair in ready if pair[0] == model and engine in ("auto", pair[1])] or [pair for pair in ready if pair[0] == model]
        if not fitting:
            raise Problem(f"The model file weights/{MODELS[model]} or the library to run it is missing. The README says how to get them.", 503)
        self.model, self.engine = fitting[0]
        path = str(WEIGHTS / MODELS[model])
        self.run = self.with_openvino(path, threads) if self.engine == "openvino" else self.with_onnxruntime(path, threads)

    @staticmethod
    def with_openvino(path: str, threads: int):
        import openvino

        # LATENCY: one picture as fast as possible, not many pictures at the same time.
        options = {"PERFORMANCE_HINT": "LATENCY"} | ({"INFERENCE_NUM_THREADS": threads} if threads else {})
        model = openvino.Core().compile_model(path, "CPU", options)
        return lambda picture: model(picture)[model.output(0)]

    @staticmethod
    def with_onnxruntime(path: str, threads: int):
        import onnxruntime

        options = onnxruntime.SessionOptions()
        options.intra_op_num_threads = threads
        session = onnxruntime.InferenceSession(path, options, providers=["CPUExecutionProvider"])
        name = session.get_inputs()[0].name
        return lambda picture: session.run(None, {name: picture})[0]

    def find(self, frame, part: tuple[int, int, int, int] | None = None) -> list[dict]:
        """The vehicles in a picture. `part` (left, top, right, bottom) looks only there, so far away vehicles look larger."""
        left, top, right, bottom = part or (0, 0, frame.shape[1], frame.shape[0])
        picture, scale, x, y = fit(frame[top:bottom, left:right])
        found = read_answer(np.asarray(self.run(picture))[0], scale, x, y, right - left, bottom - top)
        for item in found:
            box = item["box"]
            item["box"] = [box[0] + left, box[1] + top, box[2] + left, box[3] + top]
        return found


def measure(model: str, engine: str, threads: int = 0, pictures: int = 20) -> dict:
    """How long one picture takes on this computer. The first pictures are slower and do not count."""
    detector = Detector(model, engine, threads)
    frame = np.random.default_rng(0).integers(0, 255, (720, 1280, 3), np.uint8)
    times = []
    for number in range(pictures + 5):
        began = time.perf_counter()
        detector.find(frame)
        if number >= 5:
            times.append(1000 * (time.perf_counter() - began))
    typical = statistics.median(times)
    return {"model": model, "engine": engine, "threads": threads or os.cpu_count(), "ms": round(typical, 1), "per_second": round(1000 / typical, 1)}


def about_model() -> dict:
    """What export_model.py wrote down about the model files: version, picture size and test results."""
    path = WEIGHTS / "model.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}
