"""Detector checks that need no personal images."""
import numpy as np
import pytest

from config import Config
from proctor.detector import EYE_A, EYE_B, MOUTH_A, MOUTH_B, NOSE_TIP, head_ratios

FRONT = {EYE_A: (100, 100), EYE_B: (200, 100), MOUTH_A: (120, 200), MOUTH_B: (180, 200), NOSE_TIP: (150, 155)}


def test_head_ratios_front_and_turned():
    assert head_ratios(FRONT) == pytest.approx((0.0, 0.55))
    assert head_ratios({**FRONT, NOSE_TIP: (185, 155)})[0] == pytest.approx(0.35)


def test_head_ratios_ignore_roll():
    angle = np.radians(20)
    matrix = np.array([[np.cos(angle), -np.sin(angle)], [np.sin(angle), np.cos(angle)]])
    rotated = {k: tuple(matrix @ np.array(v)) for k, v in FRONT.items()}
    assert head_ratios(rotated) == pytest.approx((0.0, 0.55))


def test_blank_frame_has_no_detections():
    pytest.importorskip("mediapipe")
    from proctor.detector import Detector
    config = {k: getattr(Config, k) for k in dir(Config) if k.isupper()}
    result = Detector(config).process(np.full((480, 640, 3), 120, np.uint8))
    assert result.faces == [] and result.phones == [] and not result.low_light


def test_missing_phone_model_is_handled(tmp_path):
    from proctor.detector import PhoneDetector
    phone = PhoneDetector(tmp_path / "missing.onnx", 0.5)
    assert not phone.available and phone.detect(np.zeros((10, 10, 3), np.uint8)) == []
