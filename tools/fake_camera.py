"""Pretend to be a network camera, to try the system without one. It can also get lost on purpose.

    python tools/fake_camera.py samples/motorway.mp4                                  a camera that always works
    python tools/fake_camera.py samples/motorway.mp4 --lose-every 60 --lose-for 20    every minute it is away for 20 seconds

Then add a camera with the address http://127.0.0.1:9403/video on the page.
"""
import argparse
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import cv2


class FakeCamera:
    """Sends JPG pictures one after the other (MJPEG over HTTP), as many network cameras do."""

    def __init__(self, pictures: list[bytes], per_second: float, port: int = 0):
        self.pictures, self.per_second = pictures, per_second
        self.begin, self.away_until = time.monotonic(), 0.0
        self.sent = {}               # number of a picture -> when it was sent. A test can measure the delay with it
        camera = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                camera.answer(self)

            def log_message(self, *_):
                pass

        self.server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
        self.server.daemon_threads = True
        self.address = f"http://127.0.0.1:{self.server.server_address[1]}/video"

    def start(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def stop(self):
        self.lose(float("inf"))
        self.server.shutdown()
        self.server.server_close()

    def lose(self, seconds: float):
        """The camera is away for this long. Open connections are cut."""
        self.away_until = time.monotonic() + seconds

    def answer(self, request: BaseHTTPRequestHandler):
        if request.path != "/video" or time.monotonic() < self.away_until:
            request.send_error(404 if request.path != "/video" else 503)
            return
        request.send_response(200)
        request.send_header("Content-Type", "multipart/x-mixed-replace; boundary=picture")
        request.end_headers()
        before = -1
        try:
            while time.monotonic() >= self.away_until:
                number = int((time.monotonic() - self.begin) * self.per_second)       # a real camera does not wait for us either
                if number == before:
                    time.sleep(0.002)
                    continue
                before, picture = number, self.pictures[number % len(self.pictures)]
                self.sent.setdefault(number, time.monotonic())
                request.wfile.write(b"--picture\r\nContent-Type: image/jpeg\r\nContent-Length: %d\r\n\r\n" % len(picture) + picture + b"\r\n")
        except OSError:              # the viewer has gone
            pass


def read_pictures(path: str, most: int = 1500) -> tuple[list[bytes], float]:
    """The pictures of a video as JPG, and how many belong to one second. They are kept in memory, so only the first ones are used."""
    video, pictures = cv2.VideoCapture(path), []
    per_second = video.get(cv2.CAP_PROP_FPS) or 25
    while len(pictures) < most:
        good, frame = video.read()
        if not good:
            break
        pictures.append(cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 85])[1].tobytes())
    video.release()
    return pictures, per_second


def main():
    parser = argparse.ArgumentParser(description="Pretend to be a network camera")
    parser.add_argument("video")
    parser.add_argument("--port", type=int, default=9403)
    parser.add_argument("--lose-every", type=float, default=0, help="seconds between two interruptions. 0 means never")
    parser.add_argument("--lose-for", type=float, default=20, help="how many seconds an interruption lasts")
    arguments = parser.parse_args()
    pictures, per_second = read_pictures(arguments.video)
    if not pictures:
        raise SystemExit("This video cannot be read.")
    camera = FakeCamera(pictures, per_second, arguments.port).start()
    print(f"The camera is at {camera.address}  (press Ctrl+C to stop)")
    while True:
        time.sleep(arguments.lose_every or 3600)
        if arguments.lose_every:
            print(f"The camera is away for {arguments.lose_for:.0f} seconds.")
            camera.lose(arguments.lose_for)
            time.sleep(arguments.lose_for)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
