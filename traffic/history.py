"""Vehicles per hour or per day, for the history page."""
from datetime import date, datetime, timedelta

from traffic.problem import Problem
from traffic.store import Store

HOURS_UP_TO = 3                      # days. For a longer time the page shows days, or there would be too many bars


def read_days(start: str, end: str, today: date | None = None) -> tuple[date, date]:
    """The first and the last day. Without them: only today."""
    today = today or date.today()
    try:
        first, last = date.fromisoformat(start) if start else today, date.fromisoformat(end) if end else today
    except ValueError:
        raise Problem("Enter the days in a form like 2026-12-29.")
    if first > last:
        raise Problem("The first day must not be after the last day.")
    if (last - first).days >= 92:
        raise Problem("Choose at most 92 days.")
    return first, last


def slots(first: date, last: date, now: datetime) -> list[str]:
    """All hours (2026-12-29 10) or all days (2026-12-29) between two days, but none that lies in the future."""
    days = [first + timedelta(days=number) for number in range((last - first).days + 1)]
    if len(days) > HOURS_UP_TO:
        return [day.isoformat() for day in days if day <= now.date()]
    return [slot for day in days for hour in range(24) if (slot := f"{day.isoformat()} {hour:02d}") <= now.strftime("%Y-%m-%d %H")]


def history(store: Store, camera: int, first: date, last: date, now: datetime | None = None) -> dict:
    """`camera` 0 means all of them. An hour that nobody watched has no number. That is not the same as no traffic."""
    names = slots(first, last, now or datetime.now())
    letters = 13 if last - first < timedelta(days=HOURS_UP_TO) else 10       # so many letters of an hour are its slot
    limits, values = "hour >= ? AND hour < ?", [first.isoformat(), (last + timedelta(days=1)).isoformat()]
    if camera:
        limits, values = limits + " AND camera = ?", [*values, camera]
    counts = store.rows(f"SELECT substr(hour, 1, {letters}) AS slot, type, direction, SUM(vehicles) AS vehicles FROM hours WHERE {limits} GROUP BY 1, 2, 3", values)
    watched = {row["slot"]: row["seconds"] for row in store.rows(f"SELECT substr(hour, 1, {letters}) AS slot, SUM(seconds) AS seconds FROM watched WHERE {limits} GROUP BY 1", values)}
    rows, types = {}, {}
    for name in names:
        empty = 0 if watched.get(name) else None
        rows[name] = {"time": name + (":00" if letters == 13 else ""), "a_to_b": empty, "b_to_a": empty, "minutes_watched": round(watched.get(name, 0) / 60, 1)}
    for count in counts:
        kind = types.setdefault(count["type"], {"type": count["type"], "a_to_b": 0, "b_to_a": 0})
        column = "a_to_b" if count["direction"] == "A to B" else "b_to_a"
        kind[column] += count["vehicles"]
        if row := rows.get(count["slot"]):
            row[column] = (row[column] or 0) + count["vehicles"]
    busiest = max(rows.values(), key=lambda row: (row["a_to_b"] or 0) + (row["b_to_a"] or 0), default=None)
    total = {column: sum(kind[column] for kind in types.values()) for column in ("a_to_b", "b_to_a")}
    return {
        "rows": list(rows.values()), "types": sorted(types.values(), key=lambda kind: -kind["a_to_b"] - kind["b_to_a"]), **total,
        "busiest": busiest["time"] if busiest and (busiest["a_to_b"] or busiest["b_to_a"]) else "", "slot": "hour" if letters == 13 else "day",
    }


def today_by_camera(store: Store, today: date | None = None) -> dict[int, dict]:
    """The vehicles of today for the live page."""
    day = (today or date.today()).isoformat()
    answer = {}
    for row in store.rows("SELECT camera, direction, SUM(vehicles) AS vehicles FROM hours WHERE hour >= ? AND hour < ? GROUP BY 1, 2", (day, day + "x")):
        answer.setdefault(row["camera"], {"A to B": 0, "B to A": 0})[row["direction"]] = row["vehicles"]
    return answer
