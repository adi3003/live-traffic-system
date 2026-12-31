import pytest

from tests.helpers import car
from traffic.problem import Problem
from traffic.rules import DEFAULT_LINE, CountingLine, Standing, Watch, inside, part_to_look_at, read_setup


def test_line_tells_the_direction():
    line = CountingLine((0, 60), (100, 60), margin=1)
    assert [line.update(1, (50, y)) for y in (50, 70, 80, 40)] == ["", "A to B", "", "B to A"]


def test_shaking_on_the_line_is_not_counted_twice():
    line = CountingLine((0, 60), (100, 60), margin=1)
    assert [line.update(1, (50, y)) for y in (55, 60.5, 59.5, 60.4, 65)] == ["", "", "", "", "A to B"]


def test_driving_around_the_end_of_the_line_does_not_count():
    line = CountingLine((0, 60), (100, 60), margin=1)
    assert [line.update(1, (150, y)) for y in (50, 70)] == ["", ""]


def test_point_in_area():
    corner = [(0, 0), (10, 0), (10, 4), (4, 4), (4, 10), (0, 10)]      # the shape of an L
    assert inside((2, 8), corner) and inside((8, 2), corner)
    assert not inside((8, 8), corner) and not inside((-1, 5), corner)


def test_standing_time_starts_again_after_a_real_move():
    standing = Standing()                          # this vehicle is 40 x 40, so it stands when it moves less than 14 pixels
    looks = [(0, 100), (5, 110), (10, 100), (12, 130), (15, 131)]
    assert [standing.update(seconds, [{"id": 1, **car(x, 100, wide=40)}])[1] for seconds, x in looks] == [0, 5, 10, 0, 3]


def test_watch_reports_a_case_once_and_says_when_it_is_over():
    watch, new, over = Watch(hold=3, gap=2), [], []
    for seconds in range(12):
        # Nothing at 4 seconds, which is shorter than the gap. Over after 7 seconds.
        begun, ended = watch.update(seconds, ["jam"] if seconds < 8 and seconds != 4 else [])
        new += [(seconds, case["key"]) for case in begun]
        over += [(seconds, case["last"]) for case in ended]
    assert new == [(3, "jam")] and over == [(10, 7)]


def test_only_the_road_is_looked_at():
    right_lower_quarter = [[50, 50], [100, 50], [100, 100], [50, 100]]
    assert part_to_look_at(right_lower_quarter, 1000, 500) == (470, 190, 1000, 500)
    assert part_to_look_at([], 1000, 500) is None


def test_setup_has_defaults():
    assert read_setup({}) == {"line": DEFAULT_LINE, "road": [], "allowed": "both"}


@pytest.mark.parametrize("setup", [
    [], {"speed": 5}, {"line": [[0, 0]]}, {"line": [[0, 0], [1, 1]]}, {"line": [[0, 0], [101, 50]]}, {"line": [["a", 0], [50, 50]]},
    {"road": [[0, 0], [50, 50]]}, {"road": [[0, 0]] * 21}, {"allowed": "left"}, {"line": [[float("nan"), 0], [50, 50]]},
])
def test_wrong_setup_is_refused(setup):
    with pytest.raises(Problem):
        read_setup(setup)
