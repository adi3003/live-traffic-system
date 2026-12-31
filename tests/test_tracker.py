from tests.helpers import car
from traffic.tracker import Tracker


def follow(tracker, looks):
    """looks: [(seconds, [vehicles]), ...]. Returns the numbers that the tracker gave in every look."""
    return [[vehicle["id"] for vehicle in tracker.update(seconds, found)] for seconds, found in looks]


def test_vehicle_keeps_its_number_when_looks_come_at_uneven_times():
    # 100 pixels per second. Between 0.3 and 0.9 seconds it moves by its own length, but its place can be calculated.
    looks = [(seconds, [car(100 * seconds, 50, wide=40)]) for seconds in (0, 0.2, 0.3, 0.9, 1.0)]
    assert follow(Tracker(), looks) == [[1]] * 5


def test_fast_new_vehicle_is_found_again_without_a_known_speed():
    assert follow(Tracker(), [(0, [car(0, 50, wide=40)]), (0.2, [car(60, 50, wide=40)])]) == [[1], [1]]


def test_weak_answer_continues_a_vehicle_but_never_starts_one():
    strong, weak = car(50, 50), car(50, 50, score=0.2)
    assert follow(Tracker(), [(0, [strong]), (0.1, [strong]), (0.2, [weak])]) == [[1], [1], [1]]
    assert follow(Tracker(), [(0, [weak]), (0.1, [weak])]) == [[], []]


def test_vehicle_that_was_away_for_two_seconds_is_a_new_one():
    assert follow(Tracker(), [(0, [car(50, 50)]), (0.1, [car(50, 50)]), (2.1, [car(50, 50)])]) == [[1], [1], [2]]


def test_two_vehicles_pass_each_other():
    tracker, places = Tracker(), {}
    for look in range(21):
        seconds = look / 10
        for vehicle in tracker.update(seconds, [car(100 * seconds, 50, wide=40), car(200 - 100 * seconds, 58, wide=40)]):
            places.setdefault(vehicle["id"], []).append((vehicle["box"][0] + vehicle["box"][2]) / 2)
    assert sorted(places) == [1, 2]
    assert places[1][0] == 0 and round(places[1][-1]) == 200
    assert places[2][0] == 200 and round(places[2][-1]) == 0


def test_kind_is_decided_by_all_looks():
    tracker = Tracker()
    for look, label in enumerate(("car", "truck", "car")):
        vehicle = tracker.update(look / 10, [car(50, 50, label=label)])[0]
    assert vehicle["label"] == "car" and vehicle["looks"] == 3


def test_very_different_size_is_another_vehicle():
    assert follow(Tracker(), [(0, [car(100, 100, wide=20, high=20)]), (0.1, [car(100, 100, wide=100, high=100)])]) == [[1], [2]]
