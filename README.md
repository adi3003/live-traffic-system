# Live traffic system

Watches road cameras on **a normal computer without a graphics card**. It counts vehicles, and it reports traffic jams, stopped vehicles, wrong-way drivers and lost cameras.

How many cameras? A processor with 4 cores is enough for one or two. The page measures your own computer and warns you when there are too many. The program accepts up to 16.

![The live page](screenshots/live.png)

## Run it

```
pip install -r requirements.txt
python main.py
```

Open http://127.0.0.1:9303 and press a sample. A sample is a real road video that plays again and again.

You need Python 3.10 or newer. PyTorch and a graphics card are not needed. Nothing is sent to the internet.

**Your own camera:** open the tab Cameras, press "Add a camera", and enter its address, for example `rtsp://user:password@192.168.1.20/stream`. `0` is the camera of your computer. Then press "Change" and draw the counting line.

**No camera?** This one is pretended, and it gets lost every minute, so you can watch how the system finds it again:

```
python tools/fake_camera.py samples/motorway.mp4 --lose-every 60 --lose-for 20
```

Add it with the address `http://127.0.0.1:9403/video`.

## What it can do

- **Count** cars, trucks, buses, motorcycles and bicycles that cross a line, in both directions.
- **Report** a traffic jam, a vehicle that stands on the road, a vehicle in the wrong direction, and a camera that is away. Every alert has a picture, a beginning and an end.
- **Learn from people:** a person marks each alert as right or false alarm, and the page shows how many were right.
- **History** per hour and day, as a chart and as a CSV file. It also shows which hours were not watched, because "no number" is not the same as "no traffic".
- **Settings** for all limits, and a **speed test** that shows how many cameras your computer can handle.
- **Alerts to another program**, for example a chat room, with the environment variable `ALERT_WEBHOOK`.

| History | Alerts |
|---|---|
| ![History, with made-up numbers](screenshots/history.png) | ![Alerts](screenshots/alerts.png) |

In the first picture, the page warns that this computer is too slow for two cameras. That is true: it also ran a browser for the picture, on 4 cores. The numbers in the history picture are made up. For the alert picture, one normal direction was set as the wrong one.

## How it works

```
camera thread ─ newest picture ─┐
camera thread ─ newest picture ─┼─> worker: motion check -> model -> tracker and rules -> event store -> page
camera thread ─ newest picture ─┘
```

1. **Every camera has its own thread.** It reads all pictures but keeps only the newest one. If the computer is too slow, pictures are left out. So the page is never minutes behind the road, which happens when pictures wait in a queue.
2. **One worker, one model.** The worker always takes the camera that has waited the longest. So all cameras get the same number of looks, and the model is in the memory only once.
3. **Motion check.** The picture is made very small and compared with the last look. If nothing has moved, the model would only give the same answer again, so it is not asked. It still looks every two seconds.
4. **The model** is YOLO26s, saved for OpenVINO and ONNX Runtime with a picture size of 640 x 384. Camera pictures are wide, so this shape needs only 60% of the work of 640 x 640.
5. **The tracker works with seconds, not with pictures.** The time between two looks changes all the time. The tracker knows the speed of every vehicle and calculates where it must be now. This is my own code, about 100 lines, with tests.
6. **A lost camera** is opened again after 1, 2, 4, 8 and then every 10 seconds. After an interruption the tracker starts new, because nobody knows what happened in between.
7. **The event store** is one SQLite file. Single vehicles are deleted after 30 days, the numbers per hour stay.

Some decisions that I would explain in a review:

- **Why not count pictures?** Many trackers expect the same time between two pictures. On a busy laptop that is wrong, and vehicles would get new numbers and be counted twice or not at all.
- **Why is a short interruption no alert?** Networks have them all the time. Only a camera that is away for more than 10 seconds is worth a message. The live page still shows the number of interruptions.
- **Why one traffic jam and not twenty stopped vehicles?** Too many alerts are the same as none, because nobody reads them any more.
- **Passwords of cameras** are saved in the event store on your computer. The page, the API and the messages never show them.

## Files

| File | What it does |
|---|---|
| `main.py` | starts everything |
| `traffic/stream.py` | reads one camera, keeps the newest picture, finds a lost camera again |
| `traffic/system.py` | the worker, the list of cameras, and the alerts |
| `traffic/motion.py` | decides if the model must look |
| `traffic/detector.py` | prepares the picture, asks the model, reads its answer |
| `traffic/tracker.py` | follows vehicles from look to look |
| `traffic/rules.py`, `traffic/watcher.py` | counting line, standing vehicles, jams, wrong way |
| `traffic/store.py`, `traffic/history.py` | the event store and the numbers per hour |
| `traffic/api.py` | the web addresses |
| `traffic/settings.py`, `addresses.py`, `messenger.py`, `drawing.py`, `tables.py` | settings, camera addresses, messages, drawing, CSV |
| `static/` | the page, one script for each tab |
| `tools/` | the pretended camera, and the script that makes the model files |
| `weights/` | the model files, and where they come from |
| `tests/` | tests with stand-ins for the camera and the model |
| `kaggle/` | the measurements for the results below |

## Use it from another program

| Address | What it gives |
|---|---|
| `GET /api/health` | `ok` or `problem`, and the lost cameras |
| `GET /api/live` | numbers of all cameras now |
| `GET /api/live/{id}.jpg?after=17` | the newest picture with boxes. Waits for one that is newer than number 17 (see the header `X-Picture`) |
| `GET /api/passages?after=100` | single vehicles after number 100 |
| `GET /api/history?camera=1&start=2026-12-01&end=2026-12-03` | vehicles per hour, or per day for more than three days. Also `/api/history.csv` |
| `GET /api/alerts?state=new&kind=traffic jam&camera=1` | alerts. Also `/api/alerts.csv` |
| `PATCH /api/alerts/{id}` | `{"state": "confirmed"}` or `"false alarm"` |
| `GET, POST /api/cameras`, `PUT, DELETE /api/cameras/{id}` | `{"name": "North", "address": "rtsp://...", "active": true, "setup": {"line": [[0, 60], [100, 60]], "road": [], "allowed": "both"}}`. Points are percent of the width and height |
| `GET, PUT /api/settings` | for example `{"looks": 4}` |
| `GET, POST /api/speed` | the last speed test, or a new one |

Alerts are sent to `ALERT_WEBHOOK` as `{"camera": "North", "kind": "traffic jam", "at": "2026-12-29 10:00:05", "text": "..."}`. `DATA_DIR` moves the event store to another folder.

## Results

Measured on free Kaggle machines (Intel Xeon 2.0 to 2.2 GHz, 4 cores) with `python kaggle/run_on_kaggle.py`.

**How fast is it without a graphics card?** Time for one look (prepare, model, read the answer), middle value of about 60 real road pictures.

| Model and engine | One look (ms) | 19 of 20 looks are faster than (ms) |
|---|---|---|
| PyTorch, 640 x 640 | 241 | 257 |
| PyTorch, 640 x 384 | 154 | 179 |
| exact, ONNX Runtime | 117 | 126 |
| exact, OpenVINO | 142 | 155 |
| fast (INT8), OpenVINO | 80 | 89 |

On another Kaggle machine OpenVINO was a little faster than ONNX Runtime for the exact model (130 and 138 ms). So use the speed test on the page and not this table.

**How many cameras?** The real program with pretended cameras, each with 25 pictures per second and 1280 x 720. The delay is measured from the moment when the camera sends a picture until the same picture is on the page. Each picture has its number painted in a corner for that.

| Cameras | Looks per second and camera | Delay, middle (ms) | 19 of 20 are faster than (ms) | Processor cores used |
|---|---|---|---|---|
| 1 | 5.9 | 214 | 246 | 2.2 |
| 2 | 2.8 | 227 | 262 | 2.4 |
| 4 | 1.2 | 260 | 312 | 2.7 |
| 8 | 0.4 | 390 | 1147 | 3.0 |

This is the exact model, and the pretended cameras ran on the same 4 cores. The delay stays short even with too many cameras, because old pictures are thrown away. But the looks get fewer, and the next table shows what that costs.

**How many looks per second are needed?** Two tests. *Made road:* a script made the video, so the true numbers are known. *Real roads:* nobody wrote down the true numbers for these six videos. So the largest model (YOLO26x) looked at every single picture, and I compare with its count. That is agreement with a better model, not proof.

| Looks per second | Made road: found | Made road: too many | Real roads: found | Real roads: too many |
|---|---|---|---|---|
| 15 | 100% | 0% | 96.8% | 0.6% |
| 7.5 | 100% | 0% | 94.2% | 1.0% |
| 5 | 97.2% | 0% | 94.6% | 0.6% |
| 3 | 93.0% | 0.3% | 91.6% | 0.6% |
| 1.9 | 83.1% | 2.9% | 84.3% | 1.1% |
| 1 | 51.6% | 10.0% | 43.5% | 6.0% |

60 vehicles on the made road, 154 on the real roads. So the system needs about 3 looks per second for each camera.

**What does the small model size cost?** 600 photos of COCO val2017, where people marked every vehicle by hand. The model never saw these photos in its training.

| Model | Vehicles found | Large ones found | Answers that are right |
|---|---|---|---|
| original, up to 640 x 640 | 60.1% | 73.6% | 90.7% |
| exact, 640 x 384 | 51.6% | 66.4% | 91.4% |
| fast (INT8), 640 x 384 | 45.1% | 60.4% | 91.8% |

These photos are harder than a road camera: many of the 2,310 vehicles are tiny or half hidden. On the road videos a vehicle is seen many times, so one good look is enough.

**What does the motion check save?**

| Road | Looks without the model | Counted with the model always | Counted with the motion check |
|---|---|---|---|
| small street | 43.5% | 2 | 2 |
| country road | 4.6% | 15 | 15 |
| motorway | 0% | 25 | 25 |

It helps on quiet roads and changes no count. On a busy motorway something always moves, so it saves nothing.

**Does it find a lost camera again?** Six pretended cameras got lost again and again, for 3 to 20 seconds.

| Interruptions | Found again | Time until live again, middle and longest | Longer than 10 seconds | Alerts |
|---|---|---|---|---|
| 36 | 36 | 4.1 s and 9.1 s | 18 | 18, one for each long interruption |

Not measured: rain, snow and dark nights, real network cameras of different makers, and how often the alerts for traffic jams and stopped vehicles are right. I have no public video with enough of them.

## Limits

- With too few looks per second, fast vehicles are missed (see the third table). Below 3 looks the page warns you. Then use fewer cameras, or the fast model.
- Vehicles that hide each other can be counted as one. A camera high above the road works best.
- Speeds in km/h and number plates are not part of it.
- It is made for one computer. There is no login, so it answers only to the computer where it runs.
- A vehicle that stands at a traffic light longer than the limit gives an alert. Set the limit higher there, or to 0.

## Tests

```
pip install -r requirements-test.txt
python -m pytest
```

They need no model and no camera. With `RUN_MODEL_TESTS=1` and the files in `weights/` and `samples/`, the real model is tested too.

## Data and licences

- **Code:** AGPL-3.0, because the model comes from Ultralytics, which uses this licence.
- **Model:** [YOLO26s](https://docs.ultralytics.com/models/yolo26/) by Ultralytics (AGPL-3.0), trained by them on COCO. I did not train it. I changed its picture size and made a version with whole numbers.
- **Sample videos:** [E18-Lysaker (02)](https://commons.wikimedia.org/wiki/File:E18-Lysaker_(02).ogv) (public domain) and [Berlin Bundesautobahn 100, mov01](https://commons.wikimedia.org/wiki/File:Berlin_Bundesautobahn_100_2026-03-25_mov01.webm) (CC0), both made smaller.
- **Only for measuring, not in this repository:** two more videos of the A 100 in Berlin and [L 415](https://commons.wikimedia.org/wiki/File:Gau-Bischofsheim_-_Eine_Minute_an_der_L_415.webm) (CC0), [Motorway A40](https://commons.wikimedia.org/wiki/File:Motorway_A40_-_on_bridge_above_the_traffic.webm) (CC BY 3.0), [Intel sample videos](https://github.com/intel-iot-devkit/sample-videos) (CC BY 4.0), and [COCO val2017](https://cocodataset.org) (marks CC BY 4.0, photos by Flickr users).
