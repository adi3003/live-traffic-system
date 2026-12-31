from datetime import date, datetime

import pytest

from traffic.history import history, read_days, today_by_camera
from traffic.problem import Problem
from traffic.settings import Settings
from traffic.store import Store

NEXT_DAY = datetime(2026, 12, 29, 12, 0)


def add_camera(store, name="North"):
    return store.insert("cameras", name=name, address="0", setup="{}")


def test_history_per_hour(store):
    camera, other = add_camera(store), add_camera(store, "South")
    for at, kind, direction in (("10:05:00", "car", "A to B"), ("10:59:59", "truck", "A to B"), ("11:00:00", "car", "B to A")):
        store.add_passage(camera, f"2026-12-28 {at}", kind, direction)
    store.add_passage(other, "2026-12-28 10:30:00", "car", "A to B")
    store.add_watched(camera, "2026-12-28 10:59:00", 3600)
    store.add_watched(camera, "2026-12-28 12:10:00", 600)
    day = date(2026, 12, 28)
    reply = history(store, camera, day, day, NEXT_DAY)
    rows = {row["time"][11:]: (row["a_to_b"], row["b_to_a"], row["minutes_watched"]) for row in reply["rows"]}
    assert len(rows) == 24
    assert rows["10:00"] == (2, 0, 60) and rows["11:00"] == (None, 1, 0)
    assert rows["12:00"] == (0, 0, 10)             # watched, but nothing came
    assert rows["13:00"] == (None, None, 0)        # nobody watched
    assert (reply["a_to_b"], reply["b_to_a"], reply["busiest"]) == (2, 1, "2026-12-28 10:00")
    assert reply["types"] == [{"type": "car", "a_to_b": 1, "b_to_a": 1}, {"type": "truck", "a_to_b": 1, "b_to_a": 0}]
    assert history(store, 0, day, day, NEXT_DAY)["a_to_b"] == 3


def test_history_per_day_for_a_longer_time_and_no_future(store):
    camera = add_camera(store)
    store.add_passage(camera, "2026-12-26 10:00:00", "car", "A to B")
    reply = history(store, camera, date(2026, 12, 26), date(2026, 12, 31), NEXT_DAY)
    assert reply["slot"] == "day" and [row["time"] for row in reply["rows"]] == ["2026-12-26", "2026-12-27", "2026-12-28", "2026-12-29"]
    today = date(2026, 12, 29)
    assert len(history(store, camera, today, today, NEXT_DAY)["rows"]) == 13   # 0 to 12 o'clock


def test_days_are_checked():
    assert read_days("", "", date(2026, 12, 29)) == (date(2026, 12, 29), date(2026, 12, 29))
    for start, end in (("yesterday", ""), ("2026-12-02", "2026-12-01"), ("2026-01-01", "2026-12-01")):
        with pytest.raises(Problem):
            read_days(start, end)


def test_vehicles_of_today(store):
    camera = add_camera(store)
    store.add_passage(camera, "2026-12-28 23:59:59", "car", "A to B")
    store.add_passage(camera, "2026-12-29 00:00:00", "car", "B to A")
    assert today_by_camera(store, date(2026, 12, 29)) == {camera: {"A to B": 0, "B to A": 1}}


def test_old_data_is_deleted_but_the_hours_stay(store):
    camera = add_camera(store)
    for day in ("01", "28"):
        store.add_passage(camera, f"2026-12-{day} 10:00:00", "car", "A to B")
        (store.pictures / f"{day}.jpg").write_bytes(b"x")
        store.insert("alerts", camera=camera, kind="wrong way", at=f"2026-12-{day} 10:00:00", text="", picture=f"{day}.jpg")
    assert store.forget_old(7, NEXT_DAY) == 2
    assert [path.name for path in store.pictures.iterdir()] == ["28.jpg"]
    assert store.row("SELECT COUNT(*) AS n FROM passages")["n"] == 1 and store.row("SELECT SUM(vehicles) AS n FROM hours")["n"] == 2


def test_everything_is_still_there_after_a_restart(tmp_path):
    store = Store(tmp_path)
    camera = add_camera(store)
    store.insert("alerts", camera=camera, kind="traffic jam", at="2026-12-28 10:00:00", text="")
    Settings(store).save({"looks": 4})
    store.close()
    store = Store(tmp_path)
    store.tidy_after_start()
    assert store.row("SELECT ended FROM alerts")["ended"] != ""                # nobody saw the end of the jam
    assert Settings(store).values()["looks"] == 4
    store.close()


def test_nothing_is_saved_if_one_setting_is_wrong(store):
    settings = Settings(store)
    for changes in ({"looks": 4, "confidence": 5}, {"looks": 4, "engine": "magic"}, {"looks": "4"}, {"looks": True}, {"skip_still": 1}, {"unknown": 1}, {"looks": float("nan")}):
        with pytest.raises(Problem):
            settings.save(changes)
    assert settings.values()["looks"] == 6
    assert settings.save({"looks": 4, "engine": "onnxruntime"})["engine"] == "onnxruntime"


def test_deleting_a_camera_deletes_its_data(store):
    camera = add_camera(store)
    store.add_passage(camera, "2026-12-28 10:00:00", "car", "A to B")
    store.run("DELETE FROM cameras")
    assert store.rows("SELECT * FROM passages") == [] and store.rows("SELECT * FROM hours") == []
