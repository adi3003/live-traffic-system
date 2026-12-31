"""Live traffic system: count vehicles and notice problems on up to 16 cameras, on a normal laptop without a graphics card.

    python main.py                 starts the system and opens the page
    python main.py --port 9000     on another port
    python main.py --no-browser    without opening the browser, for example on a computer without a screen
"""
import argparse
import os
import socket
import threading
import webbrowser
from pathlib import Path

import uvicorn

from traffic.api import make_app
from traffic.messenger import Messenger
from traffic.store import Store
from traffic.system import System

PORT = 9303


def build(folder: Path) -> System:
    """The system with its event store in this folder."""
    address = os.environ.get("ALERT_WEBHOOK", "")
    messenger = Messenger(address) if address else None
    if messenger:
        messenger.start()
    return System(Store(folder), messenger)


def main():
    parser = argparse.ArgumentParser(description="Live traffic system")
    parser.add_argument("--port", type=int, default=PORT)
    parser.add_argument("--no-browser", action="store_true")
    arguments = parser.parse_args()
    with socket.socket() as test:                  # two running copies would count every vehicle twice
        if test.connect_ex(("127.0.0.1", arguments.port)) == 0:
            raise SystemExit(f"Port {arguments.port} is in use. Is the system already running? Or start it with --port.")
    system = build(Path(os.environ.get("DATA_DIR") or Path(__file__).parent / "data"))
    url = f"http://127.0.0.1:{arguments.port}"
    if not arguments.no_browser:
        threading.Timer(1.5, webbrowser.open, [url]).start()
    print(f"Open {url}  (press Ctrl+C to stop)")
    uvicorn.run(make_app(system), host="127.0.0.1", port=arguments.port, log_level="warning", timeout_graceful_shutdown=3)
    system.store.close()


if __name__ == "__main__":
    main()
