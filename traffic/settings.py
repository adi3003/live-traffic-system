"""Settings that a person can change on the page. Every setting has a default, limits and a short help text."""
import json
from dataclasses import asdict, dataclass

from traffic.problem import Problem


@dataclass(frozen=True)
class Setting:
    name: str
    label: str
    default: bool | int | float | str
    low: float | None = None
    high: float | None = None
    choices: tuple = ()
    help: str = ""

    def check(self, value):
        """Return the value in the right type, or say clearly what is wrong with it."""
        wanted = type(self.default)
        if wanted is bool:
            if not isinstance(value, bool):
                raise Problem(f"{self.label}: choose yes or no.")
            return value
        if wanted in (int, float):
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
                raise Problem(f"{self.label}: enter a number.")
            if not self.low <= value <= self.high:
                raise Problem(f"{self.label}: enter a number from {self.low} to {self.high}.")
            return wanted(value)
        if value not in self.choices:
            raise Problem(f"{self.label}: choose one of {', '.join(self.choices)}.")
        return value


FIELDS = [
    Setting("looks", "Looks per second and camera", 6, 1, 30, help="How often the model looks at each camera. If the computer is too slow for this, it does as many as it can."),
    Setting("model", "Model", "exact", choices=("exact", "fast"), help="fast calculates with whole numbers (INT8). It needs OpenVINO."),
    Setting("engine", "Engine", "auto", choices=("auto", "openvino", "onnxruntime"), help="The tab Speed shows which one is faster on this computer."),
    Setting("threads", "Processor cores for the model", 0, 0, 64, help="0 lets the engine decide. A smaller number leaves room for other programs."),
    Setting("skip_still", "Skip the model while nothing moves", True, help="Saves a lot of work at night. The model still looks every two seconds."),
    Setting("confidence", "Score that a new vehicle needs", 0.35, 0.15, 0.9, help="Lower finds more vehicles, but also things that are not vehicles."),
    Setting("stopped_seconds", "Alert: a vehicle stands for seconds", 20, 0, 3600, help="0 switches this alert off, for example at a traffic light."),
    Setting("lost_seconds", "Alert: a camera is away for seconds", 10, 0, 3600, help="Short interruptions are normal in a network. The live page shows them, but they are no alert."),
    Setting("jam_vehicles", "Alert: traffic jam from this many standing vehicles", 6, 2, 100),
    Setting("jam_seconds", "Alert: traffic jam for at least seconds", 15, 1, 3600),
    Setting("keep_days", "Delete alerts, pictures and single passages after days", 30, 1, 3650, help="The numbers per hour stay."),
]


class Settings:
    def __init__(self, store, fields: list[Setting] = FIELDS):
        self.store, self.fields = store, {field.name: field for field in fields}

    def values(self) -> dict:
        saved = {row["name"]: json.loads(row["value"]) for row in self.store.rows("SELECT * FROM settings")}
        return {name: saved.get(name, field.default) for name, field in self.fields.items()}

    def save(self, changes: dict) -> dict:
        """Check every change first. If one is wrong, nothing is saved."""
        unknown = set(changes) - set(self.fields)
        if unknown:
            raise Problem(f"Unknown setting: {', '.join(sorted(unknown))}.")
        checked = {name: self.fields[name].check(value) for name, value in changes.items()}
        with self.store.together():
            for name, value in checked.items():
                self.store.run("INSERT OR REPLACE INTO settings VALUES (?, ?)", (name, json.dumps(value)))
        return self.values()

    def describe(self) -> list[dict]:
        """Everything the page needs to draw the form."""
        values = self.values()
        kinds = {bool: "yes/no", int: "number", float: "number", str: "text"}
        return [{**asdict(field), "kind": kinds[type(field.default)], "value": values[name]} for name, field in self.fields.items()]
