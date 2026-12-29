import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from proctor import create_app                  # noqa: E402
from proctor.detector import FrameResult        # noqa: E402


class FakeDetector:
    """Returns whatever the test sets, so API tests need no models."""
    phone_available = True

    def __init__(self):
        self.result = FrameResult(brightness=120)

    def process(self, image):
        return self.result


@pytest.fixture
def detector():
    return FakeDetector()


@pytest.fixture
def app(tmp_path, detector):
    return create_app({"DATABASE": str(tmp_path / "test.db"), "TESTING": True}, detector=detector)


@pytest.fixture
def client(app):
    client = app.test_client()
    client.environ_base["HTTP_X_PROCTOR_REQUEST"] = "1"
    return client


@pytest.fixture
def jpeg():
    ok, data = cv2.imencode(".jpg", np.full((120, 160, 3), 128, np.uint8))
    assert ok
    return data.tobytes()
