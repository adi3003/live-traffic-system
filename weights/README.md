# Model files

| File | What it is |
|---|---|
| `yolo26s-640x384.onnx` | the model "exact", for OpenVINO and ONNX Runtime |
| `yolo26s-640x384-int8.xml` and `.bin` | the model "fast" with whole numbers, only for OpenVINO |
| `model.json` | where they come from, when they were made, and the test result |

Made from YOLO26s by Ultralytics (AGPL-3.0) with `python tools/export_model.py`.
