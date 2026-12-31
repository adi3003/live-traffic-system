"""The web part: every address that the page or another program can ask. The README lists them all."""
import json
import re
import time
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Body, FastAPI, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.trustedhost import TrustedHostMiddleware

from traffic.addresses import SAMPLES, check_address, without_secrets
from traffic.detector import about_model
from traffic.history import history, read_days, today_by_camera
from traffic.problem import Problem
from traffic.rules import read_setup
from traffic.store import text_time
from traffic.system import System
from traffic.tables import csv_reply

STATIC = Path(__file__).resolve().parent.parent / "static"
MOST_CAMERAS = 16
STATES = ("new", "confirmed", "false alarm")
ALERTS = "SELECT alerts.*, cameras.name AS camera_name FROM alerts JOIN cameras ON cameras.id = alerts.camera"


def make_app(system: System) -> FastAPI:
    @asynccontextmanager
    async def life(app: FastAPI):
        system.start()
        yield
        system.close()

    # The usual /docs page loads its scripts from the internet, so it is off.
    app = FastAPI(title="Live traffic system", docs_url=None, redoc_url=None, lifespan=life)
    protect(app)
    add_live_routes(app, system)
    add_camera_routes(app, system)
    add_alert_routes(app, system)
    add_history_routes(app, system)
    add_settings_routes(app, system)
    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    app.mount("/pictures", StaticFiles(directory=system.store.pictures), name="pictures")

    @app.get("/")
    def home():
        return FileResponse(STATIC / "index.html")

    return app


def protect(app: FastAPI):
    """Clear errors, and answers only for pages of this computer."""

    @app.exception_handler(Problem)
    def show_problem(request: Request, problem: Problem):
        return JSONResponse({"detail": str(problem)}, problem.status)

    @app.middleware("http")
    async def only_our_page(request: Request, call_next):
        """Another website that is open in the same browser must not be able to change anything here."""
        origin = request.headers.get("origin")
        if request.method not in ("GET", "HEAD") and origin and origin.split("://")[-1] != request.headers.get("host"):
            return JSONResponse({"detail": "This request comes from another website."}, 403)
        return await call_next(request)

    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


def jpg(content: bytes, number: int = 0) -> Response:
    return Response(content, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-Picture": str(number)})


def add_live_routes(app: FastAPI, system: System):
    @app.get("/api/health")
    def health():
        """For another program that checks if this one works."""
        live = system.live()
        lost = [camera["name"] for camera in live["cameras"] if camera["state"] == "lost"]
        return {"status": "problem" if live["problem"] or lost else "ok", "problem": live["problem"], "lost_cameras": lost}

    @app.get("/api/live")
    def live():
        today = today_by_camera(system.store)
        answer = system.live()
        for camera in answer["cameras"]:
            camera["today"] = today.get(camera["id"], {"A to B": 0, "B to A": 0})
        return {**answer, "last_alerts": system.store.rows(ALERTS + " ORDER BY alerts.id DESC LIMIT 5")}

    @app.get("/api/live/{number}.jpg")
    def live_picture(number: int, after: int = 0):
        """The newest picture with boxes. If there is none that is newer than `after`, the reply is empty after a second."""
        picture = system.live_picture(number, after)
        return jpg(picture[1], picture[0]) if picture else Response(status_code=204)

    @app.get("/api/cameras/{number}/picture.jpg")
    def plain_picture(number: int):
        return jpg(system.plain_picture(number))


# ---------- Cameras ----------


def for_page(row: dict) -> dict:
    """A camera without the password in its address."""
    return {**row, "active": bool(row["active"]), "address": without_secrets(row["address"])}


def read_camera(change: dict, old: dict | None = None) -> dict:
    """Check a new camera or the changes of an old one. What is not given stays as it is."""
    row = dict(old) if old else {"name": "", "address": "", "setup": {}, "active": True}
    unknown = set(change) - {"name", "address", "setup", "active"}
    if unknown:
        raise Problem(f"Unknown field: {', '.join(sorted(unknown))}.")
    row.update(change)
    if not isinstance(row["name"], str) or not re.fullmatch(r"\w[\w .\-]{0,39}", row["name"].strip()):
        raise Problem("A camera name has 1 to 40 letters, digits, spaces, dots or dashes.")
    row["name"], row["active"], row["setup"] = row["name"].strip(), bool(row["active"]), read_setup(row["setup"])
    if old and row["address"] == without_secrets(old["address"]):
        row["address"] = old["address"]            # the page only knows the address without the password
    elif isinstance(row["address"], str) and "***" in row["address"]:
        raise Problem("Please enter the whole address again, with its password.")
    row["address"] = check_address(row["address"])
    return row


def add_camera_routes(app: FastAPI, system: System):
    store = system.store

    def find(number: int) -> dict:
        row = store.camera(number)
        if not row:
            raise Problem("There is no such camera.", 404)
        return row

    def check_unique(name: str, number: int = 0):
        if store.row("SELECT id FROM cameras WHERE name = ? AND id != ?", (name, number)):
            raise Problem("There is already a camera with this name.", 409)

    def add(row: dict) -> dict:
        with system.lock:
            if len(store.cameras()) >= MOST_CAMERAS:
                raise Problem(f"This system can have {MOST_CAMERAS} cameras.", 409)
            check_unique(row["name"])
            number = store.insert("cameras", name=row["name"], address=row["address"], setup=json.dumps(row["setup"]), active=row["active"])
            system.open(find(number))
            return for_page(find(number))

    @app.get("/api/cameras")
    def list_cameras():
        return [for_page(row) for row in store.cameras()]

    @app.post("/api/cameras", status_code=201)
    def add_camera(camera: dict = Body()):
        return add(read_camera(camera))

    @app.put("/api/cameras/{number}")
    def change_camera(number: int, change: dict = Body()):
        with system.lock:
            row = read_camera(change, find(number))
            check_unique(row["name"], number)
            store.run("UPDATE cameras SET name = ?, address = ?, setup = ?, active = ? WHERE id = ?", (row["name"], row["address"], json.dumps(row["setup"]), row["active"], number))
            system.open(find(number))
            return for_page(find(number))

    @app.delete("/api/cameras/{number}")
    def delete_camera(number: int):
        """Delete a camera with its history, alerts and pictures."""
        with system.lock:
            find(number)
            system.close_camera(number)
            pictures = store.rows("SELECT picture FROM alerts WHERE camera = ? AND picture != ''", (number,))
            store.run("DELETE FROM cameras WHERE id = ?", (number,))
        for row in pictures:
            (store.pictures / row["picture"]).unlink(missing_ok=True)
        return {"deleted": number}

    @app.get("/api/samples")
    def list_samples():
        samples = {path.stem: json.loads(path.read_text(encoding="utf-8")) for path in sorted(SAMPLES.glob("*.json"))}
        return [{"name": name, "title": sample["title"]} for name, sample in samples.items() if (SAMPLES / sample["video"]).exists()]

    @app.post("/api/samples/{name}", status_code=201)
    def add_sample(name: str):
        """A sample is a camera that plays a video again and again."""
        path = next((path for path in SAMPLES.glob("*.json") if path.stem == name), None)
        if not path:
            raise Problem("There is no such sample.", 404)
        sample = json.loads(path.read_text(encoding="utf-8"))
        return add(read_camera({"name": sample["title"], "address": f"sample:{sample['video']}", "setup": sample["setup"]}))


# ---------- Alerts ----------


def add_alert_routes(app: FastAPI, system: System):
    store = system.store

    def find(kind: str, state: str, camera: int, limit: int) -> list[dict]:
        text, values = ALERTS, []
        limits = [(name, value) for name, value in (("alerts.kind", kind), ("alerts.state", state), ("alerts.camera", camera)) if value]
        if limits:
            text += " WHERE " + " AND ".join(f"{name} = ?" for name, _ in limits)
            values = [value for _, value in limits]
        return store.rows(text + " ORDER BY alerts.at DESC, alerts.id DESC LIMIT ?", [*values, limit])

    @app.get("/api/alerts")
    def list_alerts(kind: str = "", state: str = "", camera: int = 0):
        kinds = [row["kind"] for row in store.rows("SELECT DISTINCT kind FROM alerts ORDER BY kind")]
        counts = store.rows("SELECT kind, state, COUNT(*) AS count FROM alerts GROUP BY kind, state ORDER BY kind, state")
        return {"alerts": find(kind, state, camera, 200), "kinds": kinds, "counts": counts}

    @app.patch("/api/alerts/{number}")
    def judge_alert(number: int, change: dict = Body()):
        """A person looked at the picture and says if the alert was right."""
        if change.get("state") not in STATES:
            raise Problem(f"The state must be one of: {', '.join(STATES)}.")
        if not store.run("UPDATE alerts SET state = ? WHERE id = ?", (change["state"], number)):
            raise Problem("There is no such alert.", 404)
        return store.row(ALERTS + " WHERE alerts.id = ?", (number,))

    @app.get("/api/alerts.csv")
    def download_alerts():
        return csv_reply("alerts.csv", find("", "", 0, 100_000), ["id", "at", "ended", "camera_name", "kind", "text", "state"])


# ---------- History, settings and speed ----------


def add_history_routes(app: FastAPI, system: System):
    @app.get("/api/history")
    def show_history(camera: int = 0, start: str = "", end: str = ""):
        return history(system.store, camera, *read_days(start, end))

    @app.get("/api/history.csv")
    def download_history(camera: int = 0, start: str = "", end: str = ""):
        rows = history(system.store, camera, *read_days(start, end))["rows"]
        return csv_reply("vehicles.csv", rows, ["time", "a_to_b", "b_to_a", "minutes_watched"])

    @app.get("/api/passages")
    def list_passages(after: int = 0):
        """Single vehicles, for a program that wants to take them over. Ask again with the last id that you have."""
        return system.store.rows("SELECT * FROM passages WHERE id > ? ORDER BY id LIMIT 1000", (after,))


def add_settings_routes(app: FastAPI, system: System):
    store = system.store

    @app.get("/api/settings")
    def show_settings():
        return system.settings.describe()

    @app.put("/api/settings")
    def change_settings(changes: dict = Body()):
        system.settings.save(changes)
        system.use_settings()
        return system.settings.describe()

    @app.get("/api/speed")
    def last_speed_test():
        saved = store.row("SELECT value FROM settings WHERE name = 'speed test'")
        return {"test": json.loads(saved["value"]) if saved else None, "model": about_model()}

    @app.post("/api/speed")
    def speed_test():
        rows = system.speed_test()
        if not rows:
            raise Problem("There is no model file in the folder weights. The README says how to get it.", 503)
        store.run("INSERT OR REPLACE INTO settings VALUES ('speed test', ?)", (json.dumps({"at": text_time(time.time()), "rows": rows}),))
        return last_speed_test()
