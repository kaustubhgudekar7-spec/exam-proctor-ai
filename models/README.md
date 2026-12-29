# Models

| Purpose | Model | Where it comes from | License |
|---|---|---|---|
| Face detection | MediaPipe BlazeFace (full range) | bundled in `mediapipe==0.10.21` | Apache-2.0 |
| Head landmarks | MediaPipe Face Mesh | bundled in `mediapipe==0.10.21` | Apache-2.0 |
| Phone detection | YOLOX-Nano ONNX (COCO class "cell phone") | `python scripts/download_models.py` | Apache-2.0 (YOLOX repository) |

Source: https://github.com/Megvii-BaseDetection/YOLOX (release 0.1.1rc0).
Weights were pretrained by the YOLOX authors on the COCO dataset. This project trains no model.
`*.onnx` files are git-ignored; the download script checks a SHA-256 checksum.

To use the larger model: `python scripts/download_models.py --tiny`, then set
`EPA_PHONE_MODEL_PATH` to the full path of `yolox_tiny.onnx`. Both take 416 x 416 input.
