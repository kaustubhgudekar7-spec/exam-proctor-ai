"""Download the phone-detection model from the official YOLOX release and verify it.

    python scripts/download_models.py            # yolox_nano (default, fastest)
    python scripts/download_models.py --tiny     # yolox_tiny (larger, usually more accurate)

Face detection and face-mesh models are bundled inside the mediapipe package.
"""
import argparse
import hashlib
import sys
import urllib.request
from pathlib import Path

RELEASE = "https://github.com/Megvii-BaseDetection/YOLOX/releases/download/0.1.1rc0/"
MODELS = {
    "yolox_nano.onnx": "c789161ed43c8269fcd4e67c67eeeb4e80c622da2eb296a20bc6007bd18a0b7d",
    "yolox_tiny.onnx": "427cc366d34e27ff7a03e2899b5e3671425c262ea2291f88bb942bc1cc70b0f7",
}
MODELS_DIR = Path(__file__).resolve().parent.parent / "models"


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def download(name):
    target = MODELS_DIR / name
    if target.is_file() and sha256(target) == MODELS[name]:
        print(f"{name} already present and verified.")
        return True
    print(f"Downloading {RELEASE + name}")
    partial = target.with_suffix(".part")
    try:
        with urllib.request.urlopen(RELEASE + name, timeout=60) as response:
            partial.write_bytes(response.read())
    except OSError as exc:
        print(f"Download failed: {exc}\nYou can download the file in a browser and put it in {MODELS_DIR}")
        return False
    if sha256(partial) != MODELS[name]:
        partial.unlink()
        print("Checksum mismatch; the file was discarded.")
        return False
    partial.replace(target)
    print(f"Saved and verified: {target}")
    return True


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--tiny", action="store_true")
    args = parser.parse_args()
    MODELS_DIR.mkdir(exist_ok=True)
    sys.exit(0 if download("yolox_tiny.onnx" if args.tiny else "yolox_nano.onnx") else 1)
