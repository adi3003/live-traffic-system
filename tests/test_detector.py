import numpy as np
import pytest

from traffic import detector
from traffic.detector import Detector, fit, overlap, read_answer
from traffic.problem import Problem

CAR, TRUCK, PERSON = 2, 7, 0


def test_picture_is_made_smaller_without_stretching():
    blue = np.zeros((720, 1280, 3), np.uint8)
    blue[:, :, 0] = 255                            # OpenCV has blue first
    picture, scale, left, top = fit(blue)
    assert picture.shape == (1, 3, 384, 640) and (scale, left, top) == (0.5, 0, 12)
    assert picture[0, :, 200, 300].tolist() == [0, 0, 1]                       # the model gets red, green, blue
    assert picture[0, 0, 5, 300] == pytest.approx(114 / 255)                   # grey border


def test_answer_is_turned_into_boxes_of_the_camera_picture():
    # The box 100, 200, 300, 400 of a picture with 1280 x 720 is half as large in the model, and 12 lower.
    rows = np.array([[50, 112, 150, 212, 0.8, CAR]])
    assert read_answer(rows, 0.5, 0, 12, 1280, 720) == [{"label": "car", "score": 0.8, "box": [100, 200, 300, 400]}]


def test_only_vehicles_with_a_real_score_and_no_doubles():
    rows = np.array([
        [50, 112, 150, 212, 0.4, TRUCK],           # the same place as the car, but with a lower score
        [50, 112, 150, 212, 0.8, CAR],
        [300, 112, 350, 212, 0.9, PERSON],
        [400, 112, 500, 212, 0.05, CAR],
    ])
    assert [(item["label"], item["score"]) for item in read_answer(rows, 0.5, 0, 12, 1280, 720)] == [("car", 0.8)]


def test_box_is_cut_at_the_border_of_the_picture():
    rows = np.array([[-20, 0, 100, 100, 0.8, CAR]])
    assert read_answer(rows, 0.5, 0, 12, 1280, 720)[0]["box"] == [0, 0, 200, 176]


def test_overlap():
    assert overlap([0, 0, 10, 10], [0, 0, 10, 10]) == 1
    assert overlap([0, 0, 10, 10], [5, 0, 15, 10]) == pytest.approx(1 / 3)
    assert overlap([0, 0, 10, 10], [10, 0, 20, 10]) == 0


def test_looking_at_a_part_gives_places_in_the_whole_picture():
    one = object.__new__(Detector)                 # a detector without a model file
    one.run = lambda picture: np.array([[[0, 12, 100, 112, 0.9, CAR]]])
    # The part is 640 x 360, so nothing is made smaller, and there are 12 grey rows at the top.
    assert one.find(np.zeros((720, 1280, 3), np.uint8), part=(600, 300, 1240, 660))[0]["box"] == [600, 300, 700, 400]


def test_missing_model_file_is_said_clearly(monkeypatch, tmp_path):
    monkeypatch.setattr(detector, "WEIGHTS", tmp_path)
    assert detector.choices() == [] and detector.about_model() == {}
    with pytest.raises(Problem, match="README"):
        Detector()
