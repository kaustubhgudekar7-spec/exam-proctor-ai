"""All tunable settings. Override any value with an environment variable EPA_<NAME>."""
import os
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent


def _env(name, default, cast=float):
    value = os.environ.get(f"EPA_{name}")
    return default if value is None else cast(value)


class Config:
    HOST = "127.0.0.1"  # local only by design
    PORT = _env("PORT", 5000, int)
    DATABASE = _env("DATABASE", str(BASE_DIR / "data" / "proctor.db"), str)
    PHONE_MODEL_PATH = _env("PHONE_MODEL_PATH", str(BASE_DIR / "models" / "yolox_nano.onnx"), str)
    MAX_CONTENT_LENGTH = 2 * 1024 * 1024  # one JPEG frame is far smaller

    # Model thresholds
    FACE_CONFIDENCE = _env("FACE_CONFIDENCE", 0.6)
    PHONE_CONFIDENCE = _env("PHONE_CONFIDENCE", 0.45)

    # Head-orientation approximation (offsets from the calibrated neutral pose)
    HEAD_YAW_THRESHOLD = _env("HEAD_YAW_THRESHOLD", 0.22)
    HEAD_PITCH_THRESHOLD = _env("HEAD_PITCH_THRESHOLD", 0.15)
    CALIBRATION_FRAMES = _env("CALIBRATION_FRAMES", 10, int)

    # Below this mean grey level (0-255) a frame is treated as uncertain
    LOW_LIGHT_LEVEL = _env("LOW_LIGHT_LEVEL", 40.0)

    # Event rules, in seconds
    MIN_DURATION = {
        "no_face": _env("MIN_NO_FACE", 3.0),
        "multiple_faces": _env("MIN_MULTIPLE_FACES", 1.5),
        "head_away": _env("MIN_HEAD_AWAY", 3.0),
        "phone_visible": _env("MIN_PHONE", 1.0),
        "camera_unavailable": 0.0,
    }
    COOLDOWN = _env("COOLDOWN", 5.0)          # quiet time after an event ends
    RELEASE_GRACE = _env("RELEASE_GRACE", 1.0)  # flicker tolerated inside one event
    MAX_FRAME_GAP = _env("MAX_FRAME_GAP", 3.0)  # longer gaps are unobserved time
