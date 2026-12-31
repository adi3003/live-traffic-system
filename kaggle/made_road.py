"""Make a road video with known answers: how many cars, which way, how fast, and with which plate.

A real road video almost never comes with these answers. The cars are cut out of a real video
(https://github.com/intel-iot-devkit/sample-videos, CC BY 4.0) and moved over its road. The plates are invented and painted,
and they are larger than on a real car, so that they can be read in a picture of 1280 x 720.
"""
import random
from pathlib import Path

import cv2
import numpy as np

WIDTH, HEIGHT, FPS = 1280, 720, 15
METRE = 30                           # pixels. We choose this, so the picture is 24 metres high
LANES = [(230, 1), (640, 1), (1050, -1)]                 # middle of the lane, and 1 for down or -1 for up
CARS = {"white": (193, (112, 152, 280, 402)), "teal": (557, (138, 104, 290, 318))}      # frame and place in the source video
EMPTY = 273                          # a frame without a car
SCALE = 1.45
LETTERS, DIGITS = "ABCDEFHJKLMNPRSTUVWXYZ", "23456789"   # without letters that look like a digit
SETUP = {"line": [[0, 50], [100, 50]], "road": [[0, 100], [100, 100], [100, 0], [0, 0]], "width": WIDTH / METRE, "length": HEIGHT / METRE}


def read_frames(path: Path, numbers: list[int]) -> dict:
    video, found = cv2.VideoCapture(str(path)), {}
    for number in range(max(numbers) + 1):
        good, frame = video.read()
        if not good:
            raise ValueError(f"{path} ended before frame {max(numbers)}")
        if number in numbers:
            found[number] = frame.astype(np.float32)
    video.release()
    return found


def cut_out(frame, box, road):
    """Cut a car out of a frame. Returns the car and a mask with a soft border."""
    left, top, right, bottom = box
    car = cv2.resize(frame[top:bottom, left:right], None, fx=SCALE, fy=SCALE, interpolation=cv2.INTER_CUBIC)
    mask = np.zeros(car.shape[:2], np.float32)
    mask[5:-5, 5:-5] = 1
    mask = cv2.GaussianBlur(mask, (0, 0), 3)
    # The camera made the road darker when the car was there. Correct that, so the cut-out does not show as a square.
    border = np.median(car[mask < 0.5], axis=0)
    return car + (np.median(road.reshape(-1, 3), axis=0) - border), mask[:, :, None]


def paint_plate(car, text: str):
    """A white plate at the lower end of the car. It is drawn four times larger and then made smaller, so the letters are smooth."""
    wide, high = 116, 27
    plate = np.full((high * 4, wide * 4, 3), 245, np.uint8)
    cv2.rectangle(plate, (2, 2), (wide * 4 - 3, high * 4 - 3), (20, 20, 20), 6)
    size = cv2.getTextSize(text, cv2.FONT_HERSHEY_DUPLEX, 2.6, 6)[0]
    cv2.putText(plate, text, ((wide * 4 - size[0]) // 2, (high * 4 + size[1]) // 2), cv2.FONT_HERSHEY_DUPLEX, 2.6, (15, 15, 15), 6, cv2.LINE_AA)
    small = cv2.resize(plate, (wide, high), interpolation=cv2.INTER_AREA)
    painted = car.copy()
    top, left = round(car.shape[0] * 0.80), (car.shape[1] - wide) // 2
    painted[top:top + high, left:left + wide] = small
    return painted


def paste(picture, car, mask, x: int, y: int):
    """Lay the car on the picture with its top left corner at x, y. Parts outside the picture are left out."""
    left, top = max(0, -x), max(0, -y)
    right, bottom = min(car.shape[1], picture.shape[1] - x), min(car.shape[0], picture.shape[0] - y)
    if right <= left or bottom <= top:
        return
    place, share = picture[y + top:y + bottom, x + left:x + right], mask[top:bottom, left:right]
    place[:] = car[top:bottom, left:right] * share + place * (1 - share)


def plan(cars_per_lane: int, heights: dict[str, int], seed: int) -> list[dict]:
    """Decide for every car: when it starts, how fast it is and which plate it has. Cars in one lane never touch."""
    chance, cars = random.Random(seed), []
    for lane, (_, way) in enumerate(LANES):
        before = None
        for _ in range(cars_per_lane):
            name, kmh = chance.choice(list(heights)), chance.randint(14, 48)
            speed = kmh / 3.6 * METRE                    # pixels per second
            way_length = HEIGHT + heights[name]
            start = chance.uniform(0, 1.5)
            if before:
                gap = 60 + max(heights.values())
                behind_at_start = before["start"] + gap / before["speed"]
                behind_at_end = before["end"] - (way_length - gap) / speed
                start = max(behind_at_start, behind_at_end) + chance.uniform(0, 0.8)
            plate = "".join(chance.choice(group) for group in ("Q", LETTERS, DIGITS, DIGITS, LETTERS, LETTERS, LETTERS))
            before = {"lane": lane, "way": way, "car": name, "kmh": kmh, "speed": speed, "start": start, "end": start + way_length / speed, "plate": plate}
            # The app looks at the lower edge of the car. It crosses the line in the middle of the picture at this time.
            lower_edge = HEIGHT / 2 if way > 0 else HEIGHT + heights[name] - HEIGHT / 2
            before["crosses"] = start + lower_edge / speed
            cars.append(before)
    return cars


def make_road(source: Path, target: Path, cars_per_lane: int = 14, seed: int = 0) -> list[dict]:
    """Write the video and return the true answers."""
    frames = read_frames(source, [EMPTY, *(number for number, _ in CARS.values())])
    empty = frames[EMPTY]
    road = cv2.resize(empty[empty.shape[0] // 2:], (WIDTH, HEIGHT), interpolation=cv2.INTER_CUBIC)
    shapes = {name: cut_out(frames[number], box, road) for name, (number, box) in CARS.items()}
    cars = plan(cars_per_lane, {name: car.shape[0] for name, (car, _) in shapes.items()}, seed)
    painted = [paint_plate(shapes[car["car"]][0], car["plate"]) for car in cars]
    writer = cv2.VideoWriter(str(target), cv2.VideoWriter_fourcc(*"VP80"), FPS, (WIDTH, HEIGHT))
    for number in range(int((max(car["end"] for car in cars) + 1) * FPS)):
        seconds, picture = number / FPS, road.copy()
        for car, body in zip(cars, painted):
            if car["start"] <= seconds <= car["end"]:
                gone = (seconds - car["start"]) * car["speed"]
                y = gone - body.shape[0] if car["way"] > 0 else HEIGHT - gone
                paste(picture, body, shapes[car["car"]][1], LANES[car["lane"]][0] - body.shape[1] // 2, round(y))
        writer.write(np.clip(picture, 0, 255).astype(np.uint8))
    writer.release()
    return [{"direction": "A to B" if car["way"] > 0 else "B to A", "kmh": car["kmh"], "plate": car["plate"], "at": round(car["crosses"], 2)} for car in sorted(cars, key=lambda car: car["crosses"])]
