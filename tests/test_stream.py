import time
from pathlib import Path

import cv2
import numpy as np

from tests.helpers import FakeSource, wait_for
from traffic.stream import WAITS, Stream


def test_only_the_newest_picture_is_kept():
    stream = Stream("rtsp://camera", open_it=lambda source: FakeSource(5, step=10))
    assert stream.read_until_it_breaks()
    assert (stream.received, stream.film, stream.state) == (5, 1, "live")
    assert stream.take().frame[0, 0, 0] == 50      # picture 5, the older four are gone
    assert stream.take() is None


class CountedWaits:
    """Stands in for the event that ends the thread. It writes down the waiting times instead of waiting."""

    def __init__(self, most: int):
        self.waits, self.most = [], most

    def is_set(self):
        return len(self.waits) >= self.most

    def wait(self, seconds):
        self.waits.append(seconds)


def test_lost_camera_is_opened_again_with_growing_waits():
    sources = [FakeSource(3)] + [FakeSource(0) for _ in range(7)]
    waiting = iter(sources)
    stream = Stream("rtsp://camera", open_it=lambda source: next(waiting))
    stream.closing = CountedWaits(8)
    stream.run()
    assert stream.closing.waits == [*WAITS, 10, 10, 10]        # 1, 2, 4, 8, 10, 10, 10, 10
    assert stream.state == "lost" and all(source.released for source in sources)


def test_camera_comes_back_as_a_new_film():
    sources = iter([FakeSource(2), FakeSource(0), FakeSource(1000, pause=0.01)])
    stream = Stream("rtsp://camera", waits=(0.01,), open_it=lambda source: next(sources))
    stream.start()
    wait_for(lambda: stream.film == 2 and stream.state == "live")
    stream.close()
    stream.join(5)
    assert not stream.is_alive()


def test_sample_plays_at_its_own_speed_and_starts_again():
    stream = Stream(Path("sample.mp4"), open_it=lambda source: FakeSource(10, per_second=50))
    began = time.monotonic()
    stream.start()
    wait_for(lambda: stream.film == 3)
    stream.close()
    assert time.monotonic() - began >= 0.35        # two times 10 pictures, 50 in a second, are 0.4 seconds
    assert stream.state == "live"


def test_error_of_opencv_counts_as_lost():
    def broken(source):
        return cv2.resize(np.zeros((0, 0, 3), np.uint8), (5, 5))

    assert not Stream("rtsp://camera", open_it=broken).read_until_it_breaks()
