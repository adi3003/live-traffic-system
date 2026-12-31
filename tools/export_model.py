"""Make the model files in the folder weights from the public YOLO26s model. You need this only if you want to change the model.

    pip install -r requirements-export.txt
    python tools/export_model.py

exact: ONNX with normal numbers (32 bit). OpenVINO and ONNX Runtime can both read it.
fast:  OpenVINO with whole numbers (INT8). It is a quarter of the size. 128 public pictures show the converter how large the numbers become.
"""
import json
import shutil
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from traffic.detector import HEIGHT, MODELS, WEIGHTS, WIDTH


def main():
    import ultralytics

    WEIGHTS.mkdir(exist_ok=True)
    # nms=False keeps the answer of the model as it is: at most 300 objects, each found only once. So no clean-up step is needed.
    options = {"imgsz": [HEIGHT, WIDTH], "nms": False}
    exact = ultralytics.YOLO("yolo26s.pt").export(format="onnx", **options)
    shutil.move(exact, WEIGHTS / MODELS["exact"])
    folder = Path(ultralytics.YOLO("yolo26s.pt").export(format="openvino", quantize=8, data="coco128.yaml", **options))
    for ending in (".xml", ".bin"):
        shutil.move(next(folder.glob(f"*{ending}")), (WEIGHTS / MODELS["fast"]).with_suffix(ending))
    facts = {
        "Model": "YOLO26s by Ultralytics, without extra training", "Learned from": "COCO, 118,287 public photos", "Licence": "AGPL-3.0",
        "Picture size": f"{WIDTH} x {HEIGHT}", "Made with": f"ultralytics {ultralytics.__version__}", "Made on": date.today().isoformat(),
    }
    (WEIGHTS / "model.json").write_text(json.dumps(facts, indent=2), encoding="utf-8")
    for path in sorted(WEIGHTS.iterdir()):
        print(f"{path.name}: {path.stat().st_size / 1e6:.1f} MB")


if __name__ == "__main__":
    main()
