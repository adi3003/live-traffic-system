"""Check where a camera is, and never show its password."""
import re
from pathlib import Path
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from traffic.problem import Problem

SAMPLES = Path(__file__).resolve().parent.parent / "samples"
NETWORK = ("rtsp", "rtsps", "http", "https")


def check_address(text) -> str:
    """Allowed are network cameras, webcams (a number) and our own samples. A file path is refused, so nobody can read files with it."""
    text = text.strip() if isinstance(text, str) else ""
    if re.fullmatch(r"\d{1,2}", text):
        return text
    if text.startswith("sample:"):
        sample_file(text)
        return text
    try:
        parts = urlsplit(text)
        if parts.scheme in NETWORK and parts.hostname and len(text) <= 500 and not re.search(r"\s", text):
            parts.port               # says now if the port is not a number
            return text
    except ValueError:
        pass
    raise Problem("Enter an address like rtsp://user:password@192.168.1.20/stream or http://192.168.1.20/video, or 0 for the camera of this computer.")


def sample_file(address: str) -> Path:
    """The video of a sample, for an address like sample:motorway.mp4."""
    name = address.removeprefix("sample:")
    path = next((path for path in SAMPLES.glob("*.mp4") if path.name == name), None)
    if not path:
        raise Problem("There is no such sample.", 404)
    return path


def without_secrets(address: str) -> str:
    """rtsp://admin:1234@camera/live?key=abc becomes rtsp://admin:***@camera/live?key=***. Only this form is shown and logged."""
    parts = urlsplit(address)
    if parts.scheme not in NETWORK:
        return address
    place = parts.netloc
    if "@" in place:
        user = place.rsplit("@", 1)[0].split(":")[0]
        place = f"{user}:***@{place.rsplit('@', 1)[1]}"
    query = urlencode([(name, "***") for name, _ in parse_qsl(parts.query, keep_blank_values=True)], safe="*")
    return urlunsplit((parts.scheme, place, parts.path, query, ""))
