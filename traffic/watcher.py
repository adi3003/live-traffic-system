"""Everything that is known about one road at this moment. It gets the vehicles of one look and says what has happened.

It knows nothing about cameras, threads or the database. So a test can play through an hour of traffic in a second.
"""
from traffic.rules import CountingLine, Standing, Watch, inside, to_pixels, wheels
from traffic.tracker import Tracker

STANDS = 3.0                         # seconds. In a traffic jam, vehicles that stand for this long are counted


class Watcher:
    def __init__(self, setup: dict, settings: dict, width: int, height: int):
        self.setup, self.settings = setup, settings
        self.road = to_pixels(setup["road"], width, height)
        self.tracker = Tracker(settings["confidence"])
        self.line = CountingLine(*to_pixels(setup["line"], width, height), margin=0.01 * height)
        self.standing = Standing()
        self.stopped, self.jam = Watch(0, gap=5), Watch(settings["jam_seconds"], gap=10)
        self.counted = set()         # a vehicle is counted only once, even if it turns around on the line

    def look(self, seconds: float, found: list[dict]) -> dict:
        """`seconds` can be any clock that goes on evenly. Returns vehicles, passages, new alerts and alerts that are over."""
        on_road = [item for item in found if not self.road or inside(wheels(item["box"]), self.road)]
        vehicles = self.tracker.update(seconds, on_road)
        passages, alerts = [], []
        for vehicle in vehicles:
            direction = self.line.update(vehicle["id"], wheels(vehicle["box"]))
            if direction and vehicle["id"] not in self.counted:
                self.counted.add(vehicle["id"])
                passages.append({"type": vehicle["label"], "direction": direction, "box": vehicle["box"]})
                if self.setup["allowed"] not in ("both", direction):
                    alerts.append({"kind": "wrong way", "key": vehicle["id"], "text": f"A {vehicle['label']} drove from {direction}", "box": vehicle["box"]})
        times = self.standing.update(seconds, vehicles)
        for vehicle in vehicles:
            vehicle["stands"] = round(times[vehicle["id"]], 1)
        more, over = self.check_standing(seconds, {vehicle["id"]: vehicle for vehicle in vehicles}, times)
        self.forget()
        return {"vehicles": vehicles, "passages": passages, "alerts": alerts + more, "over": over}

    def check_standing(self, seconds: float, vehicles: dict[int, dict], times: dict[int, float]) -> tuple[list[dict], list[dict]]:
        """One vehicle that stands is a danger. Many of them are a traffic jam, and then only the jam is reported."""
        most = self.settings["jam_vehicles"]
        many = sum(time >= STANDS for time in times.values()) >= most
        jams, jams_over = self.jam.update(seconds, ["jam"] if many else [])
        limit = self.settings["stopped_seconds"]
        # The time already counts from the moment when the vehicle stopped, so the watch itself does not have to wait.
        stopped, stopped_over = self.stopped.update(seconds, [number for number, time in times.items() if limit and time >= limit and not many])
        alerts = [{"kind": "traffic jam", "key": "jam", "text": f"{most} or more vehicles are standing", "box": None} for _ in jams]
        alerts += [{"kind": "stopped vehicle", "key": case["key"], "text": f"A {vehicles[case['key']]['label']} has been standing for {times[case['key']]:.0f} seconds", "box": vehicles[case["key"]]["box"]} for case in stopped]
        over = [{"kind": "traffic jam", **case} for case in jams_over] + [{"kind": "stopped vehicle", **case} for case in stopped_over]
        return alerts, over

    def forget(self):
        """Throw away what belongs to vehicles that have left. Without this, the memory would be full after some weeks."""
        for known in (self.line.last_clear, self.standing.places):
            for number in [number for number in known if number not in self.tracker.tracks]:
                del known[number]
        self.counted &= self.tracker.tracks.keys()
