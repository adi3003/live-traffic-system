"""Make the model files, measure everything with public data, and take pictures of the page. For a Kaggle notebook with internet
and a GPU. No key is needed. The GPU is only used by the large model that we compare with. The system itself runs on the processor.

    python kaggle/run_on_kaggle.py                    everything, about 20 minutes
    python kaggle/run_on_kaggle.py --quick            a short trial with less data
    python kaggle/run_on_kaggle.py --only live        one part (can be used more than once): photos, speed, rates, motion, live, interruptions, pages
    python kaggle/run_on_kaggle.py --skip-install     when the packages are already there

Every wrong answer is printed as: input, expected, got. The numbers are in kaggle_results.json. Everything that belongs in the
repository (weights, samples, screenshots) is in the folder "repository" of live_traffic_output.zip.

The last line is ALL DONE or FINISHED WITH ERRORS. A wrong answer of a model is not an error, it is part of the numbers.
An error is a crash, a failed test or a broken page.
"""
import argparse
import json
import os
import platform
import shutil
import subprocess
import sys
import time
import traceback
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if not os.access(ROOT, os.W_OK):     # Kaggle datasets are read-only
    copy = Path("/kaggle/working") / ROOT.name
    shutil.copytree(ROOT, copy, dirs_exist_ok=True)      # copy again each time, so new code is used
    ROOT = copy
sys.path[:0] = [str(ROOT), str(ROOT / "kaggle")]
OUTPUT = ROOT / "kaggle_output"
PARTS = ["photos", "speed", "rates", "motion", "live", "interruptions", "pages"]
results, problems = {}, []


def shell(command: str):
    print("$", command, flush=True)
    subprocess.run(command, shell=True, check=True, stdout=subprocess.DEVNULL)


def install():
    shell(f'"{sys.executable}" -m pip install -q -r "{ROOT / "requirements.txt"}" -r "{ROOT / "requirements-export.txt"}" "pytest>=8" "httpx>=0.27" psutil playwright')
    if not shutil.which("ffmpeg"):
        shell("apt-get update -qq && apt-get install -y -qq ffmpeg")
    if wanted("pages"):
        shell(f'"{sys.executable}" -m playwright install --with-deps chromium')


def wanted(part: str) -> bool:
    return not arguments.only or part in arguments.only


def run_tests(name: str, *options: str, **env):
    """Run the tests, keep the full output in a file and print the end of it."""
    done = subprocess.run([sys.executable, "-m", "pytest", "-q", *options], cwd=ROOT, env={**os.environ, **env}, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    (OUTPUT / f"{name}.txt").write_text(done.stdout, encoding="utf-8")
    print(done.stdout[-6000:], flush=True)
    results[name] = done.stdout.strip().splitlines()[-1] if done.stdout.strip() else "no output"
    if done.returncode:
        problems.append(f"{name}: a test failed, see kaggle_output/{name}.txt")


def step(name: str, work):
    """One part of the work. If it crashes, the others still run."""
    print(f"\n##### {name}", flush=True)
    began = time.time()
    try:
        answer = work()
        if answer is not None:
            results[name] = answer
    except Exception as error:
        traceback.print_exc()
        problems.append(f"{name}: {type(error).__name__}: {str(error)[:300]}")
    print(f"({time.time() - began:.0f} seconds)", flush=True)


def make_models():
    from traffic.detector import MODELS, WEIGHTS

    if all((WEIGHTS / name).exists() for name in MODELS.values()):
        print("The model files are already there.")
        return
    work = OUTPUT / "export"
    work.mkdir(exist_ok=True)
    subprocess.run([sys.executable, str(ROOT / "tools/export_model.py")], cwd=work, check=True)
    shutil.rmtree(work)


def make_samples():
    import road_data

    folder = ROOT / "samples"
    for name, clip in (("motorway", "E18 in Norway"), ("city", "A 100 in Berlin, day")):
        road_data.make_smaller(road_data.clip(clip), folder / f"{name}.mp4")
        print(f"{name}.mp4: {(folder / f'{name}.mp4').stat().st_size / 1e6:.1f} MB")


def speed():
    import measure
    import road_data

    frames = [frame for _, frame in measure.read_frames(road_data.clip("E18 in Norway"), 2)]
    return measure.check_speed(frames)


def add_test_to_model_file():
    """Write the test result next to the model, so the page can show it."""
    photos, path = results.get("photos"), ROOT / "weights/model.json"
    if photos and path.exists():
        exact = photos["models"]["exact, 640 x 384 (OpenVINO)"]
        facts = json.loads(path.read_text(encoding="utf-8"))
        facts["Test"] = f"found {exact['found_percent']}% of {photos['vehicles']} marked vehicles in {photos['photos']} photos (COCO val2017), and {exact['answers_that_are_right_percent']}% of its answers were right"
        path.write_text(json.dumps(facts, indent=2), encoding="utf-8")


# ---------- Pictures of the page ----------

def fill_history(app, camera: int):
    """Made-up numbers of one day for the picture of the history page. The name of the camera says that they are made up."""
    from traffic.store import Store

    store, day = Store(app.data), (date.today() - timedelta(days=1)).isoformat()
    for hour in range(5, 23):
        store.run("INSERT INTO watched VALUES (?, ?, ?)", (camera, f"{day} {hour:02d}", 3600 if hour != 13 else 1500))
        rush = max(0, 1 - abs(hour - 8) / 4), max(0, 1 - abs(hour - 17) / 4)
        for direction, strong, weak in (("A to B", *rush), ("B to A", *reversed(rush))):
            for kind, share in (("car", 1), ("truck", 0.12), ("bus", 0.03)):
                store.run("INSERT INTO hours VALUES (?, ?, ?, ?, ?)", (camera, f"{day} {hour:02d}", kind, direction, round(share * (260 + 900 * strong + 500 * weak))))
    store.close()
    return day


def pages():
    """Open every page of the running system, look for errors, and save a picture."""
    from playwright.sync_api import sync_playwright

    import measure

    folder = ROOT / "screenshots"
    folder.mkdir(exist_ok=True)
    with measure.App() as app, sync_playwright() as player:
        for sample in app.ask("GET", "samples"):
            app.ask("POST", f"samples/{sample['name']}")
        # For a picture of an alert, one normal direction is called the wrong one.
        app.add("Wrong-way test", "sample:motorway.mp4", {"line": [[43, 50], [72, 100]], "allowed": "A to B"})
        example = app.ask("POST", "cameras", json={"name": "Made-up example", "address": "0", "active": False})["id"]
        day = fill_history(app, example)
        time.sleep(40)
        test = [camera["id"] for camera in app.live().values() if camera["name"] == "Wrong-way test"][0]
        app.ask("PUT", f"cameras/{test}", json={"active": False})
        time.sleep(5)

        def live(page):
            page.wait_for_function("document.querySelectorAll('.live img[src^=blob]').length >= 2", timeout=30_000)
            page.wait_for_timeout(2000)

        def history(page):
            page.click("#tab-history")
            page.wait_for_selector("#history-chart svg", timeout=20_000)
            page.select_option("#history-camera", str(example))
            page.fill("#history-start", day)
            page.fill("#history-end", day)
            page.wait_for_function("document.querySelector('#history-totals b')?.textContent > '0'", timeout=20_000)

        def alerts(page):
            page.click("#tab-alerts")
            page.wait_for_selector("#alert-list .event img", timeout=20_000)

        def cameras(page):
            page.click("#tab-cameras")
            page.click("#camera-list .camera:first-child button")
            page.wait_for_selector("#camera-drawing:not([hidden])", timeout=20_000)

        def settings(page):
            page.click("#tab-settings")
            page.wait_for_selector(".setting", timeout=20_000)

        def speed_page(page):
            page.click("#tab-speed")
            page.click("#run-speed")
            page.wait_for_selector("#speed-result td", timeout=240_000)

        browser = player.chromium.launch()
        for name, width, action in (("live", 1180, live), ("history", 1180, history), ("alerts", 1180, alerts), ("cameras", 1180, cameras), ("settings", 1180, settings), ("speed", 1180, speed_page), ("phone", 390, live)):
            take_picture(browser, f"http://127.0.0.1:{app.port}", folder, name, width, action)
        browser.close()
        return {"counted_in_the_samples": {camera["name"]: camera["today"] for camera in app.live().values()}, "health": app.ask("GET", "health")}


def take_picture(browser, address: str, folder: Path, name: str, width: int, action):
    page, errors = browser.new_page(viewport={"width": width, "height": 860}), []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.on("console", lambda message: errors.append(message.text) if message.type == "error" and "favicon" not in str(message.location) else None)
    try:
        page.goto(address)
        page.wait_for_selector("#tabs button")
        action(page)
        page.wait_for_timeout(1000)
        page.screenshot(path=str(folder / f"{name}.png"), full_page=True)
        wide = page.evaluate("document.documentElement.scrollWidth")
        if wide > width + 1:
            problems.append(f"page {name}: it is {wide} pixels wide on a screen of {width}")
        if "error" in (page.locator("#status").get_attribute("class") or ""):
            problems.append(f"page {name}: it shows the message: {page.locator('#status').inner_text()}")
        print(f"page {name}: ok", flush=True)
    except Exception as error:
        problems.append(f"page {name}: {type(error).__name__}: {str(error)[:300]}")
        page.screenshot(path=str(OUTPUT / f"failed-{name}.png"))
    if errors:
        problems.append(f"page {name}: errors in the browser: {errors[:3]}")
    page.close()


def processor() -> str:
    info = Path("/proc/cpuinfo")
    names = [line.split(":", 1)[1].strip() for line in info.read_text().splitlines() if line.startswith("model name")] if info.exists() else []
    return names[0] if names else platform.processor()


def main():
    began, quick = time.time(), arguments.quick
    shutil.rmtree(OUTPUT, ignore_errors=True)
    OUTPUT.mkdir(parents=True)
    if not arguments.skip_install:
        install()
    print("\n##### light tests, no model", flush=True)
    run_tests("light_tests", RUN_MODEL_TESTS="0")
    results["computer"] = {"processor": processor(), "cores": os.cpu_count(), "python": platform.python_version()}
    step("models", make_models)
    import measure                   # only now, because it needs the packages

    step("samples", make_samples)
    work = {
        "photos": lambda: measure.check_photos(60 if quick else 600), "speed": speed, "rates": lambda: measure.check_rates(quick), "motion": measure.check_motion,
        "live": lambda: measure.check_live(10 if quick else 25), "interruptions": lambda: measure.check_interruptions(quick), "pages": pages,
    }
    for name in PARTS:
        if wanted(name):
            step(name, work[name])
            if name == "photos":
                add_test_to_model_file()
    print("\n##### tests with the model", flush=True)
    run_tests("model_tests", "-m", "model", RUN_MODEL_TESTS="1")

    for name in ("weights", "samples", "screenshots"):
        if (ROOT / name).exists():
            shutil.copytree(ROOT / name, OUTPUT / "repository" / name, dirs_exist_ok=True)
    problems.extend(measure.problems)
    results.update(quick_trial=quick, problems=problems, total_minutes=round((time.time() - began) / 60, 1))
    measure.save_misses(OUTPUT)
    (OUTPUT / "kaggle_results.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    print("\n##### results")
    for name, value in results.items():
        print(f"{name}: {json.dumps(value, ensure_ascii=False)}")
    folder = Path("/kaggle/working") if Path("/kaggle/working").exists() else ROOT
    print("Saved:", shutil.make_archive(str(folder / "live_traffic_output"), "zip", OUTPUT))
    for problem in problems:
        print("PROBLEM:", problem)
    print("FINISHED WITH ERRORS" if problems else "ALL DONE")
    sys.exit(1 if problems else 0)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--only", action="append", choices=PARTS)
    parser.add_argument("--quick", action="store_true")
    parser.add_argument("--skip-install", action="store_true")
    arguments = parser.parse_args()
    main()
