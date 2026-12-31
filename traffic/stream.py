"""Read one camera in its own thread, day and night.

Two rules make it a live system:
1. Only the newest picture is kept. If the computer is too slow, pictures are left out, but what we see is never old.
2. A camera that is lost is opened again. The waiting time grows, so a dead camera does not keep the computer busy.
"""
import os
import threading
import time
from collections import deque
from dataclasses import dataclass
from pathlib import Path

# OpenCV reads these when it opens a camera.
# TCP instead of UDP: a lost packet makes the picture a little late, but never grey.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
# No messages from FFmpeg, because they could show an address with its password.
os.environ.setdefault("OPENCV_FFMPEG_LOGLEVEL", "-8")

import cv2

TIMEOUT = 8                          # seconds without an answer until a camera counts as lost
WAITS = (1, 2, 4, 8, 10)             # seconds until the next try: after an interruption, after the first failed try, and so on


@dataclass
class Picture:
    film: int                        # goes up after every interruption, because then we do not know what happened in between
    at: float                        # time of the day when it arrived (seconds since 1970), for the database
    clock: float                     # the same moment on a clock that is never corrected, for speeds and waiting times
    frame: object


def open_source(source: str | Path):
    """`source` is a network address, the number of a webcam, or the path of a sample video."""
    if isinstance(source, Path):
        return cv2.VideoCapture(str(source))
    if source.isdigit():
        return cv2.VideoCapture(int(source))
    return cv2.VideoCapture(source, cv2.CAP_FFMPEG, [cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, TIMEOUT * 1000, cv2.CAP_PROP_READ_TIMEOUT_MSEC, TIMEOUT * 1000])


class Stream(threading.Thread):
    """States: connecting (nothing was seen yet), live, and lost."""

    def __init__(self, source: str | Path, waits=WAITS, open_it=open_source):
        super().__init__(daemon=True, name="camera")
        self.source, self.waits, self.open_it = source, waits, open_it
        self.state, self.since = "connecting", time.time()
        self.film, self.received = 0, 0
        self.arrivals = deque(maxlen=60)
        self.newest = None
        self.lock, self.closing = threading.Lock(), threading.Event()

    def run(self):
        failures = 0
        while not self.closing.is_set():
            if self.read_until_it_breaks():
                failures = 0
                if isinstance(self.source, Path):
                    continue                       # a sample video is over: play it again
            else:
                failures += 1
            self.change("lost")
            self.closing.wait(self.waits[min(failures, len(self.waits) - 1)])

    def read_until_it_breaks(self) -> bool:
        """Returns True if at least one picture came."""
        source, count = None, 0
        try:
            source = self.open_it(self.source)
            # A file could be read much faster than it was filmed, so we wait between its pictures.
            pause = 1 / (source.get(cv2.CAP_PROP_FPS) or 25) if isinstance(self.source, Path) else 0
            begin = time.monotonic()
            while not self.closing.is_set():
                good, frame = source.read()
                if not good or frame is None:
                    break
                if count == 0:
                    self.film += 1
                count += 1
                if pause:
                    self.closing.wait(max(0, begin + count * pause - time.monotonic()))
                self.keep(frame)
                self.change("live")
        except cv2.error as error:                 # OpenCV raises this for some broken streams
            print(f"A camera could not be read (OpenCV error {error.code}).")
        finally:
            if source is not None:
                source.release()
        return count > 0

    def keep(self, frame):
        now = time.monotonic()
        with self.lock:
            self.newest = Picture(self.film, time.time(), now, frame)     # an older picture that nobody took is dropped here
            self.received += 1
            self.arrivals.append(now)

    def take(self) -> Picture | None:
        """The newest picture. It is given away only once."""
        with self.lock:
            picture, self.newest = self.newest, None
        return picture

    def change(self, state: str):
        if state != self.state:
            self.since, self.state = time.time(), state

    def pictures_per_second(self) -> float:
        with self.lock:
            times = list(self.arrivals)
        if len(times) < 2 or time.monotonic() - times[-1] > 3:
            return 0.0
        return (len(times) - 1) / max(0.001, times[-1] - times[0])

    def close(self):
        self.closing.set()
