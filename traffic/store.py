"""The event store: one SQLite file that is still correct after a power cut.

Single passages are kept for some days. The numbers per hour are kept for ever: they are small, and the history needs only them.
"""
import json
import sqlite3
import threading
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

TIME = "%Y-%m-%d %H:%M:%S"           # times are text like 2026-12-29 10:00:05, so SQLite can sort and compare them
TABLES = """
CREATE TABLE IF NOT EXISTS cameras (
    id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE, address TEXT NOT NULL,
    setup TEXT NOT NULL, active INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS passages (            -- one row for every vehicle that crossed the line
    id INTEGER PRIMARY KEY, camera INTEGER NOT NULL REFERENCES cameras(id) ON DELETE CASCADE,
    at TEXT NOT NULL, type TEXT NOT NULL, direction TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS passages_by_time ON passages(at);
CREATE TABLE IF NOT EXISTS hours (               -- the same vehicles, counted per hour
    camera INTEGER NOT NULL REFERENCES cameras(id) ON DELETE CASCADE, hour TEXT NOT NULL,      -- 2026-12-29 10
    type TEXT NOT NULL, direction TEXT NOT NULL, vehicles INTEGER NOT NULL,
    PRIMARY KEY (camera, hour, type, direction)
);
CREATE TABLE IF NOT EXISTS watched (             -- how many seconds of an hour the camera was really watched
    camera INTEGER NOT NULL REFERENCES cameras(id) ON DELETE CASCADE, hour TEXT NOT NULL, seconds REAL NOT NULL,
    PRIMARY KEY (camera, hour)
);
CREATE TABLE IF NOT EXISTS alerts (
    id INTEGER PRIMARY KEY, camera INTEGER NOT NULL REFERENCES cameras(id) ON DELETE CASCADE,
    kind TEXT NOT NULL, at TEXT NOT NULL, ended TEXT NOT NULL DEFAULT '', text TEXT NOT NULL,
    picture TEXT NOT NULL DEFAULT '',
    state TEXT NOT NULL DEFAULT 'new'            -- new, confirmed or false alarm
);
CREATE INDEX IF NOT EXISTS alerts_by_time ON alerts(at);
CREATE TABLE IF NOT EXISTS settings (name TEXT PRIMARY KEY, value TEXT NOT NULL);
"""


def text_time(seconds: float) -> str:
    """Seconds since 1970 as local time."""
    return datetime.fromtimestamp(seconds).strftime(TIME)


class Store:
    """A small layer over sqlite3. One connection is shared by all threads, so a lock lets only one of them in."""

    def __init__(self, folder: Path):
        self.pictures = folder / "pictures"
        self.pictures.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()
        self.connection = sqlite3.connect(folder / "traffic.db", check_same_thread=False, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA foreign_keys = ON")
        self.connection.execute("PRAGMA journal_mode = WAL")      # every change is first written to a second file, so a power cut breaks nothing
        self.connection.executescript(TABLES)

    def rows(self, sql: str, values=()) -> list[dict]:
        with self.lock:
            return [dict(row) for row in self.connection.execute(sql, values)]

    def row(self, sql: str, values=()) -> dict | None:
        found = self.rows(sql, values)
        return found[0] if found else None

    def run(self, sql: str, values=()) -> int:
        """Change something. Returns how many rows were changed."""
        with self.lock:
            return self.connection.execute(sql, values).rowcount

    def insert(self, table: str, **values) -> int:
        """Add one row and return its number. Table and column names come from our code, never from a visitor."""
        names, marks = ", ".join(values), ", ".join("?" * len(values))
        with self.lock:
            return self.connection.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(values.values())).lastrowid

    @contextmanager
    def together(self):
        """All changes inside this block are saved together, or none of them."""
        with self.lock:
            self.connection.execute("BEGIN")
            try:
                yield
            except BaseException:
                self.connection.execute("ROLLBACK")
                raise
            self.connection.execute("COMMIT")

    def close(self):
        with self.lock:
            self.connection.close()

    # ---------- Cameras ----------

    def cameras(self) -> list[dict]:
        return [{**row, "setup": json.loads(row["setup"])} for row in self.rows("SELECT * FROM cameras ORDER BY name")]

    def camera(self, number: int) -> dict | None:
        return next((camera for camera in self.cameras() if camera["id"] == number), None)

    # ---------- What happens on the road ----------

    def add_passage(self, camera: int, at: str, kind: str, direction: str):
        with self.together():
            self.insert("passages", camera=camera, at=at, type=kind, direction=direction)
            self.run(
                "INSERT INTO hours VALUES (?, ?, ?, ?, 1) ON CONFLICT (camera, hour, type, direction) DO UPDATE SET vehicles = vehicles + 1",
                (camera, at[:13], kind, direction),
            )

    def add_watched(self, camera: int, at: str, seconds: float):
        self.run(
            "INSERT INTO watched VALUES (?, ?, ?) ON CONFLICT (camera, hour) DO UPDATE SET seconds = MIN(3600, seconds + excluded.seconds)",
            (camera, at[:13], seconds),
        )

    def forget_old(self, days: int, now: datetime | None = None) -> int:
        """Delete single passages, alerts and pictures that are older than this. Returns how many rows were deleted."""
        limit = ((now or datetime.now()) - timedelta(days=days)).strftime(TIME)
        for alert in self.rows("SELECT picture FROM alerts WHERE at < ? AND picture != ''", (limit,)):
            (self.pictures / alert["picture"]).unlink(missing_ok=True)
        return self.run("DELETE FROM passages WHERE at < ?", (limit,)) + self.run("DELETE FROM alerts WHERE at < ?", (limit,))

    def tidy_after_start(self):
        """After a power cut some alerts have no end. Nobody knows when they ended, so they end now."""
        self.run("UPDATE alerts SET ended = ? WHERE ended = '' AND kind IN ('camera lost', 'traffic jam', 'stopped vehicle')", (datetime.now().strftime(TIME),))
