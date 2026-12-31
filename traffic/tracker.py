"""Follow vehicles from look to look, also when the time between two looks changes all the time.

Most trackers count pictures and expect the same time between them. Here pictures are left out whenever the computer is busy.
So this tracker works with seconds: it knows how fast a vehicle moves and calculates where it must be now.
The idea to use weak answers of the model for vehicles that are already known comes from ByteTrack.
"""
from collections import Counter
from dataclasses import dataclass, field

from traffic.detector import overlap

KEEP = 1.5                           # seconds. A vehicle that was not seen for this long has left
KEEP_NEW = 1.2                       # seconds, for one that was seen only once. It was probably nothing
NEAR, FAR = 0.3, 1.0                 # boxes are made this much larger on every side before they are compared
LOWEST = 0.1                         # boxes must share at least this much after that
LARGEST_CHANGE = 2.5                 # a vehicle does not become so much larger or smaller between two looks


@dataclass
class Track:
    id: int
    box: list
    seconds: float
    looks: int = 1
    speed: tuple | None = None       # pixels per second to the right and down. Not known after only one look
    labels: Counter = field(default_factory=Counter)

    def expected(self, seconds: float) -> list:
        """Where the box must be now if the vehicle went on as before."""
        x, y = (value * (seconds - self.seconds) for value in self.speed or (0, 0))
        return [self.box[0] + x, self.box[1] + y, self.box[2] + x, self.box[3] + y]

    def seen(self, seconds: float, found: dict):
        old, new, passed = middle(self.box), middle(found["box"]), seconds - self.seconds
        if passed > 0:
            now = (new[0] - old[0]) / passed, (new[1] - old[1]) / passed
            # Boxes shake, so the old speed counts too.
            self.speed = now if self.speed is None else tuple(0.6 * a + 0.4 * b for a, b in zip(now, self.speed))
        self.box, self.seconds, self.looks = found["box"], seconds, self.looks + 1
        self.labels[found["label"]] += 1

    def label(self) -> str:
        """The kind that was seen most often. A model can take a van for a car in one picture and for a truck in the next."""
        return self.labels.most_common(1)[0][0]


def middle(box) -> tuple[float, float]:
    return (box[0] + box[2]) / 2, (box[1] + box[3]) / 2


def larger(box, share: float) -> list:
    wide, high = share * (box[2] - box[0]), share * (box[3] - box[1])
    return [box[0] - wide, box[1] - high, box[2] + wide, box[3] + high]


def likeness(a, b, margin: float) -> float:
    """From 0 to 1. With the margin, boxes that only stand close to each other also count, the closer the more."""
    ratio = (a[2] - a[0]) * (a[3] - a[1]) / ((b[2] - b[0]) * (b[3] - b[1]))
    return overlap(larger(a, margin), larger(b, margin)) if 1 / LARGEST_CHANGE < ratio < LARGEST_CHANGE else 0.0


class Tracker:
    def __init__(self, sure: float = 0.35):
        """`sure` is the score that a new vehicle needs. Weaker answers can only continue a vehicle that is already known."""
        self.sure, self.tracks, self.next_id = sure, {}, 1

    def update(self, seconds: float, found: list[dict]) -> list[dict]:
        """Returns the vehicles that are seen now, each with its number (id), kind, and in how many looks it was seen."""
        self.tracks = {track.id: track for track in self.tracks.values() if seconds - track.seconds <= (KEEP if track.looks > 1 else KEEP_NEW)}
        strong, weak = [item for item in found if item["score"] >= self.sure], [item for item in found if item["score"] < self.sure]
        waiting, now = list(self.tracks.values()), []

        def join(tracks: list[Track], items: list[dict], margin: float):
            """Give every track the item that fits best. The best pair comes first."""
            pairs = [(likeness(track.expected(seconds), item["box"], margin), a, b) for a, track in enumerate(tracks) for b, item in enumerate(items)]
            used, taken = set(), set()
            for share, a, b in sorted(pairs, reverse=True):
                if share < LOWEST:
                    break
                if a in used or b in taken:
                    continue
                used.add(a)
                taken.add(b)
                tracks[a].seen(seconds, items[b])
                waiting.remove(tracks[a])
                now.append((tracks[a], items[b]))
            return [item for b, item in enumerate(items) if b not in taken]

        strong = join(waiting[:], strong, NEAR)
        # After one look nobody knows the speed. So a new vehicle can be further away from its first place.
        strong = join([track for track in waiting if track.speed is None], strong, FAR)
        join([track for track in waiting if track.looks > 1], weak, NEAR)
        for item in strong:
            track = Track(self.next_id, item["box"], seconds, labels=Counter([item["label"]]))
            self.tracks[track.id] = track
            self.next_id += 1
            now.append((track, item))
        return [{**item, "id": track.id, "label": track.label(), "looks": track.looks} for track, item in now]
