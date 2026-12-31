"""Draw what the system knows into the picture."""
import cv2
import numpy as np

from traffic.rules import to_pixels

WIDEST = 960                         # pixels. Larger pictures only make the page slower
GREEN, RED, YELLOW, WHITE, BLACK = (90, 200, 80), (60, 60, 235), (0, 200, 255), (255, 255, 255), (20, 20, 20)      # blue, green, red


def smaller(frame) -> tuple[np.ndarray, float]:
    """A copy that is not wider than the limit, and its scale."""
    scale = min(1, WIDEST / frame.shape[1])
    if scale == 1:
        return frame.copy(), 1.0
    return cv2.resize(frame, (WIDEST, round(frame.shape[0] * scale)), interpolation=cv2.INTER_AREA), scale


def write(picture, text: str, x: float, y: float, colour):
    """Text on a dark field, so it can be read everywhere. x and y are its lower left corner."""
    (wide, high), _ = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.5, 1)
    x, y = int(min(max(0, x), picture.shape[1] - wide - 6)), int(max(high + 6, y))
    cv2.rectangle(picture, (x, y - high - 6), (x + wide + 6, y + 2), BLACK, -1)
    cv2.putText(picture, text, (x + 3, y - 3), cv2.FONT_HERSHEY_SIMPLEX, 0.5, colour, 1, cv2.LINE_AA)


def draw_box(picture, box, scale: float, colour, text: str):
    x1, y1, x2, y2 = (round(value * scale) for value in box)
    cv2.rectangle(picture, (x1, y1), (x2, y2), colour, 2)
    write(picture, text, x1, y1, colour)


def draw_live(frame, setup: dict, vehicles: list[dict], stopped_seconds: float) -> np.ndarray:
    """The picture for the page: road area, counting line with its two sides, and all vehicles."""
    picture, scale = smaller(frame)
    height, width = picture.shape[:2]
    if setup["road"]:
        cv2.polylines(picture, [np.array(to_pixels(setup["road"], width, height), np.int32)], True, WHITE, 1, cv2.LINE_AA)
    (x1, y1), (x2, y2) = to_pixels(setup["line"], width, height)
    cv2.line(picture, (round(x1), round(y1)), (round(x2), round(y2)), YELLOW, 2, cv2.LINE_AA)
    length = max(1.0, ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5)
    across = -(y2 - y1) / length * 22, (x2 - x1) / length * 22          # from the line to side B
    middle = (x1 + x2) / 2, (y1 + y2) / 2
    write(picture, "B", middle[0] + across[0], middle[1] + across[1] + 6, YELLOW)
    write(picture, "A", middle[0] - across[0], middle[1] - across[1] + 6, YELLOW)
    for vehicle in vehicles:
        stands = stopped_seconds and vehicle["stands"] >= stopped_seconds
        draw_box(picture, vehicle["box"], scale, RED if stands else GREEN, f"{vehicle['label']} {vehicle['id']}" + (f" {vehicle['stands']:.0f}s" if stands else ""))
    return picture


def draw_alert(frame, box, text: str) -> np.ndarray:
    """The picture that is saved with an alert."""
    picture, scale = smaller(frame)
    if box:
        draw_box(picture, box, scale, RED, text)
    return picture


def as_jpg(picture) -> bytes:
    return cv2.imencode(".jpg", picture, [cv2.IMWRITE_JPEG_QUALITY, 80])[1].tobytes()
