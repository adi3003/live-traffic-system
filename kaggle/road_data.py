"""Public data for the measurements. Nothing here needs a login, a key or a payment.

Road videos: Wikimedia Commons. The licence of each one is in the list below.
Photos with vehicles that people marked by hand: COCO val2017, https://cocodataset.org. The marks are CC BY 4.0. The photos
come from Flickr and keep the licence of their owners. They are only used for measuring, and none of them is in this repository.
"""
import json
import subprocess
import tempfile
import time
import urllib.error
import urllib.request
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zipfile import ZipFile

DATA = Path(tempfile.gettempdir()) / "live-traffic-data"
COMMONS = "https://upload.wikimedia.org/wikipedia/commons/"
COCO = "http://images.cocodataset.org/"
CARS = "https://github.com/intel-iot-devkit/sample-videos/raw/master/person-bicycle-car-detection.mp4"      # CC BY 4.0
VEHICLE_CLASSES = (2, 3, 4, 6, 8)     # bicycle, car, motorcycle, bus, truck. COCO counts from 1, the model from 0
CLIPS = {                            # the lines were drawn by hand, in percent of the width and height
    "E18 in Norway": {"file": "2/26/E18-Lysaker_%2802%29.ogv", "line": [[43, 50], [72, 100]], "licence": "public domain"},
    "A 100 in Berlin, day": {"file": "e/e4/Berlin_Bundesautobahn_100_2026-03-25_mov01.webm", "line": [[29, 71], [66, 71]], "licence": "CC0"},
    "A 100 in Berlin, tunnel": {"file": "e/ec/Berlin_Bundesautobahn_100_2026-03-25_mov02.webm", "line": [[28, 75], [66, 75]], "licence": "CC0"},
    "A 100 in Berlin, evening": {"file": "0/01/Berlin_Bundesautobahn_100_2026-03-25_mov04.webm", "line": [[36, 75], [68, 75]], "licence": "CC0"},
    "A 40 in Germany": {"file": "7/75/Motorway_A40_-_on_bridge_above_the_traffic.webm", "line": [[18, 72], [72, 72]], "licence": "CC BY 3.0"},
    "L 415, country road": {"file": "5/58/Gau-Bischofsheim_-_Eine_Minute_an_der_L_415.webm", "line": [[35, 25], [35, 55]], "licence": "CC0"},
}


def fetch(url: str, name: str) -> Path:
    """Download a file once. Tries again when the network fails or the server is busy."""
    path = DATA / name
    if path.exists():
        return path
    path.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "dataset-reader/1.0"})
    for attempt in range(6):
        try:
            with urllib.request.urlopen(request, timeout=60) as reply, open(f"{path}.part", "wb") as file:
                while block := reply.read(1 << 20):
                    file.write(block)
            return Path(f"{path}.part").rename(path)
        except urllib.error.HTTPError as error:
            if error.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise
        except OSError:
            if attempt == 5:
                raise
        time.sleep(5 * attempt + 5)


def clip(name: str) -> Path:
    file = CLIPS[name]["file"]
    return fetch(COMMONS + file, "clips/" + file.rsplit("/", 1)[1].replace("%28", "").replace("%29", ""))


def make_smaller(source: Path, target: Path, width: int = 960):
    """A small MP4 without sound for the folder samples."""
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-i", str(source), "-vf", f"scale={width}:-2", "-an", "-c:v", "libx264", "-crf", "25", "-pix_fmt", "yuv420p", str(target)], check=True)


def marked_photos(count: int) -> list[dict]:
    """The first photos of COCO val2017 that show a vehicle: [{path, boxes: [(class number of the model, box)], crowds: [box]}]."""
    archive = fetch(COCO + "annotations/annotations_trainval2017.zip", "annotations.zip")
    with ZipFile(archive) as file:
        marks = json.loads(file.read("annotations/instances_val2017.json"))
    boxes, crowds = defaultdict(list), defaultdict(list)
    model_number = {number: place for place, number in enumerate(sorted(kind["id"] for kind in marks["categories"]))}
    for mark in marks["annotations"]:
        if mark["category_id"] in VEHICLE_CLASSES:
            x, y, wide, high = mark["bbox"]
            box = [x, y, x + wide, y + high]
            if mark["iscrowd"]:
                crowds[mark["image_id"]].append(box)        # many vehicles that were not marked one by one
            else:
                boxes[mark["image_id"]].append((model_number[mark["category_id"]], box))
    names = {image["id"]: image["file_name"] for image in marks["images"]}
    numbers = sorted(boxes)[:count]
    with ThreadPoolExecutor(16) as pool:
        paths = list(pool.map(lambda number: fetch(COCO + "val2017/" + names[number], "photos/" + names[number]), numbers))
    return [{"path": path, "boxes": boxes[number], "crowds": crowds[number]} for number, path in zip(numbers, paths)]
