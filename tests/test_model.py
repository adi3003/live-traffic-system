"""Needs the files in the folder weights. Run with RUN_MODEL_TESTS=1."""
import json

import cv2
import pytest

from traffic.addresses import SAMPLES
from traffic.detector import VEHICLES, Detector, choices, measure

pytestmark = pytest.mark.model


def first_picture():
    sample = json.loads((SAMPLES / "motorway.json").read_text(encoding="utf-8"))
    good, frame = cv2.VideoCapture(str(SAMPLES / sample["video"])).read()
    assert good
    return frame


@pytest.mark.parametrize("model, engine", [("exact", "openvino"), ("exact", "onnxruntime"), ("fast", "openvino")])
def test_every_engine_finds_vehicles_on_the_motorway(model, engine):
    assert (model, engine) in choices()
    frame = first_picture()
    found = [item for item in Detector(model, engine).find(frame) if item["score"] > 0.35]
    assert len(found) >= 5 and {item["label"] for item in found} <= set(VEHICLES.values())
    for item in found:
        x1, y1, x2, y2 = item["box"]
        assert 0 <= x1 < x2 <= frame.shape[1] and 0 <= y1 < y2 <= frame.shape[0]


def test_both_engines_give_the_same_answer():
    frame = first_picture()
    one, other = (Detector("exact", engine).find(frame) for engine in ("openvino", "onnxruntime"))
    strong = [[item for item in found if item["score"] > 0.4] for found in (one, other)]
    assert len(strong[0]) == len(strong[1])
    for a, b in zip(*strong):
        assert a["label"] == b["label"] and a["box"] == pytest.approx(b["box"], abs=2)


def test_speed_is_measured():
    result = measure("exact", "openvino", pictures=5)
    assert result["ms"] > 0 and result["per_second"] == pytest.approx(1000 / result["ms"], rel=0.05)
