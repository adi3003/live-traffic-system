"""The rules of the road: which way a vehicle crossed the line, who stands still, and when that is worth an alert. No model is needed here."""
import math

from traffic.problem import Problem

DIRECTIONS = ("both", "A to B", "B to A")
DEFAULT_LINE = [[0, 60], [100, 60]]
MOVED = 0.35                         # of its own size. A vehicle that moved less than this from its place is standing


def read_points(value, count: int | None = None, name: str = "area") -> list[list[float]]:
    """Check points that were drawn on the page: [[x, y], ...] in percent of the width and height."""
    good = isinstance(value, list) and all(
        isinstance(point, list) and len(point) == 2 and all(isinstance(number, (int, float)) and 0 <= number <= 100 for number in point) for point in value
    )
    if not good:
        raise Problem(f"The {name} must be a list of points, each with x and y from 0 to 100.")
    if (count and len(value) != count) or (not count and not 3 <= len(value) <= 20):
        raise Problem(f"The {name} needs {count or '3 to 20'} points.")
    return [[float(number) for number in point] for point in value]


def read_setup(setup) -> dict:
    """Check what was drawn for a camera. The road area is optional: with it, parked cars next to the road are not looked at."""
    if not isinstance(setup, dict) or set(setup) - {"line", "road", "allowed"}:
        raise Problem("A camera set-up has the parts line, road and allowed.")
    line = read_points(setup.get("line") or DEFAULT_LINE, 2, "counting line")
    if math.dist(*line) < 5:
        raise Problem("The counting line is too short. Move its two ends apart.")
    allowed = setup.get("allowed", "both")
    if allowed not in DIRECTIONS:
        raise Problem(f"The allowed direction must be one of: {', '.join(DIRECTIONS)}.")
    return {"line": line, "road": read_points(setup["road"], name="road area") if setup.get("road") else [], "allowed": allowed}


def to_pixels(points, width: int, height: int) -> list[tuple[float, float]]:
    return [(x * width / 100, y * height / 100) for x, y in points]


def part_to_look_at(road: list, width: int, height: int) -> tuple[int, int, int, int] | None:
    """The upright box around the road area, with a small border. Only this part of the picture goes to the model."""
    if not road:
        return None
    xs, ys = zip(*to_pixels(road, width, height))
    # Vehicles stand on the road but are higher than it, so there is more border at the top.
    left, top, right, bottom = min(xs) - 0.03 * width, min(ys) - 0.12 * height, max(xs) + 0.03 * width, max(ys) + 0.03 * height
    left, top, right, bottom = max(0, int(left)), max(0, int(top)), min(width, int(right)), min(height, int(bottom))
    return (left, top, right, bottom) if right - left >= 32 and bottom - top >= 32 else None


def wheels(box) -> tuple[float, float]:
    """Where a vehicle touches the road: the middle of the lower edge of its box."""
    return (box[0] + box[2]) / 2, box[3]


def inside(point, area) -> bool:
    """True if the point is inside the area. A line to the right crosses the border an odd number of times."""
    x, y = point
    answer = False
    for (x1, y1), (x2, y2) in zip(area, area[1:] + area[:1]):
        if (y1 > y) != (y2 > y) and x < x1 + (y - y1) / (y2 - y1) * (x2 - x1):
            answer = not answer
    return answer


def paths_cross(a, b, c, d) -> bool:
    """True if the straight path a-b crosses the straight path c-d."""
    def turn(p, q, r):
        return (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])

    return turn(a, b, c) * turn(a, b, d) <= 0 and turn(c, d, a) * turn(c, d, b) <= 0


class CountingLine:
    """Counts a vehicle when it moves from one side of a line to the other.

    Standing at the first point and looking at the second one, side A is on the left and side B is on the right.
    Close to the line the side is not sure, so a shaking box is not counted twice.
    """

    def __init__(self, start, end, margin: float):
        self.start, self.end, self.margin = start, end, margin
        self.last_clear = {}         # vehicle -> (side, place) from the last time the side was clear

    def side(self, place) -> str:
        """"A", "B" or "" for too close to the line."""
        (x, y), (x1, y1), (x2, y2) = place, self.start, self.end
        distance = ((x2 - x1) * (y - y1) - (y2 - y1) * (x - x1)) / math.dist(self.start, self.end)
        return "" if abs(distance) <= self.margin else "B" if distance > 0 else "A"

    def update(self, vehicle: int, place) -> str:
        """Returns "A to B" or "B to A" when the vehicle has just crossed the line, else an empty text."""
        side = self.side(place)
        if not side:
            return ""
        before = self.last_clear.get(vehicle)
        self.last_clear[vehicle] = (side, place)
        if before and before[0] != side and paths_cross(before[1], place, self.start, self.end):
            return f"{before[0]} to {side}"
        return ""


class Standing:
    """Knows for how long every vehicle has been standing."""

    def __init__(self):
        self.places = {}             # vehicle -> (since when, where)

    def update(self, seconds: float, vehicles: list[dict]) -> dict[int, float]:
        answer = {}
        for vehicle in vehicles:
            place, (x1, y1, x2, y2) = wheels(vehicle["box"]), vehicle["box"]
            since, where = self.places.get(vehicle["id"], (seconds, place))
            if math.dist(place, where) > MOVED * math.sqrt((x2 - x1) * (y2 - y1)):
                since, where = seconds, place
            self.places[vehicle["id"]] = since, where
            answer[vehicle["id"]] = seconds - since
        return answer


class Watch:
    """Follows cases such as "vehicle 7 is standing" and reports every case only once.

    hold: a case is reported when it has lasted this many seconds.
    gap:  the case goes on when it is missing for up to this many seconds, because a model misses some pictures.
    """

    def __init__(self, hold: float, gap: float):
        self.hold, self.gap = hold, gap
        self.running = {}            # key -> the case that is going on now

    def update(self, seconds: float, active) -> tuple[list[dict], list[dict]]:
        """Say which cases are true now. Returns the cases that must be reported now, and the reported ones that are over."""
        new, over = [], []
        for key in active:
            case = self.running.setdefault(key, {"key": key, "start": seconds, "last": seconds, "reported": False})
            case["last"] = seconds
            if not case["reported"] and seconds - case["start"] >= self.hold:
                case["reported"] = True
                new.append(case)
        for key in [key for key, case in self.running.items() if seconds - case["last"] > self.gap]:
            case = self.running.pop(key)
            if case["reported"]:
                over.append(case)
        return new, over
