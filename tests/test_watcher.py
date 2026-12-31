from tests.helpers import car
from traffic.rules import read_setup
from traffic.settings import FIELDS
from traffic.watcher import Watcher

DEFAULTS = {field.name: field.default for field in FIELDS}
LINE = {"line": [[0, 50], [100, 50]]}


def watch(setup: dict, looks, **changes):
    """Show all looks to a watcher for a picture of 1000 x 1000. Returns it and everything that it reported, each with its time."""
    watcher = Watcher(read_setup(setup), {**DEFAULTS, **changes}, 1000, 1000)
    news = {"passages": [], "alerts": [], "over": []}
    for seconds, found in looks:
        result = watcher.look(seconds, found)
        for name, items in news.items():
            items.extend((seconds, item) for item in result[name])
    return watcher, news


def drive_down(first: int = 400, last: int = 600, label: str = "car"):
    """200 pixels per second, one look every 0.2 seconds."""
    return [(step / 5, [car(500, y, label=label)]) for step, y in enumerate(range(first, last + 1, 40))]


def test_vehicle_is_counted_once_with_type_and_direction():
    _, news = watch(LINE, drive_down(label="bus"))
    assert [(item["type"], item["direction"]) for _, item in news["passages"]] == [("bus", "A to B")]
    assert news["alerts"] == []


def test_wrong_way_gives_an_alert():
    _, news = watch({**LINE, "allowed": "B to A"}, drive_down())
    assert [(alert["kind"], alert["text"]) for _, alert in news["alerts"]] == [("wrong way", "A car drove from A to B")]


def test_vehicle_outside_the_road_is_not_seen():
    left_half = [[0, 0], [40, 0], [40, 100], [0, 100]]
    _, news = watch({**LINE, "road": left_half}, drive_down())
    assert news["passages"] == []


def test_stopped_vehicle_is_reported_once_and_ends_when_it_leaves():
    looks = [(seconds, [car(500, 800)] if seconds <= 25 else []) for seconds in range(35)]
    watcher, news = watch(LINE, looks, stopped_seconds=20)
    assert [(seconds, alert["kind"], alert["text"]) for seconds, alert in news["alerts"]] == [(20, "stopped vehicle", "A car has been standing for 20 seconds")]
    assert [(seconds, case["kind"], case["last"]) for seconds, case in news["over"]] == [(31, "stopped vehicle", 25)]
    assert not watcher.standing.places and not watcher.tracker.tracks          # nothing stays in the memory


def test_no_alert_for_standing_when_it_is_switched_off():
    _, news = watch(LINE, [(seconds, [car(500, 800)]) for seconds in range(60)], stopped_seconds=0)
    assert news["alerts"] == []


def test_traffic_jam_is_one_alert_and_not_one_for_every_vehicle():
    row = [car(100 + 150 * number, 800) for number in range(6)]
    _, news = watch(LINE, [(seconds, row) for seconds in range(40)], jam_vehicles=6, jam_seconds=15, stopped_seconds=20)
    # After 3 seconds the vehicles count as standing, and then the jam must last for 15 seconds.
    assert [(seconds, alert["kind"], alert["text"]) for seconds, alert in news["alerts"]] == [(18, "traffic jam", "6 or more vehicles are standing")]


def test_five_vehicles_are_not_yet_a_jam():
    row = [car(100 + 150 * number, 800) for number in range(5)]
    _, news = watch(LINE, [(seconds, row) for seconds in range(40)], jam_vehicles=6, stopped_seconds=0)
    assert news["alerts"] == []
