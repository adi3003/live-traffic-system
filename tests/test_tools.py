"""The messenger and the pretend camera, with a real network connection inside this computer."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import cv2
import numpy as np
import pytest

from tests.helpers import wait_for
from tools.fake_camera import FakeCamera, read_pictures
from traffic.messenger import Messenger
from traffic.stream import Stream


@pytest.fixture
def receiver():
    """A server that writes down what it gets. The first answer is an error."""
    received = []

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            received.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
            self.send_response(500 if len(received) == 1 else 200)
            self.end_headers()

        def log_message(self, *_):
            pass

    server = HTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/alerts", received
    server.shutdown()
    server.server_close()


def test_message_is_sent_again_after_an_error(receiver):
    address, received = receiver
    messenger = Messenger(address, waits=(0, 0.01, 0.01))
    messenger.start()
    messenger.send({"kind": "wrong way"})
    wait_for(lambda: len(received) == 2)
    assert received == [{"kind": "wrong way"}] * 2


def test_receiver_that_does_not_answer_is_given_up():
    assert Messenger("http://127.0.0.1:9/alerts", waits=(0, 0)).deliver({"kind": "wrong way"}) is False


def test_only_web_addresses_get_messages():
    with pytest.raises(SystemExit):
        Messenger("file:///tmp/alerts")


def jpg(brightness: int) -> bytes:
    return cv2.imencode(".jpg", np.full((120, 160, 3), brightness, np.uint8))[1].tobytes()


def test_system_reads_the_pretend_camera_and_finds_it_again():
    camera = FakeCamera([jpg(brightness) for brightness in range(50, 200, 10)], per_second=25).start()
    stream = Stream(camera.address, waits=(0.2,))
    stream.start()
    try:
        wait_for(lambda: stream.state == "live", 20)
        assert stream.take().frame.shape == (120, 160, 3)
        camera.lose(1)
        wait_for(lambda: stream.state == "lost", 20)
        wait_for(lambda: stream.state == "live" and stream.film == 2, 20)
    finally:
        stream.close()
        camera.stop()


def test_pictures_are_read_from_a_video(tmp_path):
    path = str(tmp_path / "road.avi")
    writer = cv2.VideoWriter(path, cv2.VideoWriter_fourcc(*"MJPG"), 10, (160, 120))
    for brightness in range(0, 200, 20):
        writer.write(np.full((120, 160, 3), brightness, np.uint8))
    writer.release()
    pictures, per_second = read_pictures(path, most=7)
    assert len(pictures) == 7 and per_second == 10 and pictures[0][:2] == b"\xff\xd8"
