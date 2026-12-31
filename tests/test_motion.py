import numpy as np

from traffic.motion import MotionCheck


def picture(brightness: int = 0):
    return np.full((720, 1280, 3), brightness, np.uint8)


def test_only_a_change_needs_the_model():
    check, with_car = MotionCheck(), picture()
    with_car[300:360, 600:660] = 200
    assert [check.moved(0, picture()), check.moved(0.1, picture()), check.moved(0.2, with_car), check.moved(0.3, with_car)] == [True, False, True, False]


def test_the_model_looks_every_two_seconds_anyway():
    check = MotionCheck()
    assert [check.moved(seconds, picture()) for seconds in (0, 1, 1.9, 2, 3)] == [True, False, False, True, False]


def test_slow_change_is_noticed():
    """Every picture is only a little brighter than the one before, but it is compared with the last look."""
    check = MotionCheck()
    assert [check.moved(step / 10, picture(4 * step)) for step in range(5)] == [True, False, False, False, True]
