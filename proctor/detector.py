"""Frame-level detection only: faces, head orientation and mobile phones.

Nothing here identifies a person, and no frame is written to disk.
"""
import logging
import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np

log = logging.getLogger(__name__)

PHONE_CLASS_ID = 67      # "cell phone" in the 80-class COCO list used by YOLOX
YOLOX_INPUT = 416        # yolox_nano / yolox_tiny export size

# MediaPipe Face Mesh landmark indices
NOSE_TIP, EYE_A, EYE_B, MOUTH_A, MOUTH_B = 1, 33, 263, 61, 291


@dataclass
class FrameResult:
    faces: list = field(default_factory=list)    # [{"box": [x,y,w,h] (0-1), "confidence": f}]
    phones: list = field(default_factory=list)
    head: tuple = None                           # (yaw_ratio, pitch_ratio) or None
    brightness: float = 0.0
    low_light: bool = False
    inference_ms: float = 0.0


def head_ratios(points):
    """Approximate head orientation from 2-D landmark geometry.

    `points` maps landmark index -> (x, y) in pixels. Returns (yaw, pitch):
      yaw   - nose offset sideways from the eye midpoint / eye distance (about 0 facing the camera)
      pitch - nose position between the eye line (0) and the mouth line (1)
    Both are measured in a frame aligned with the eyes, so head roll has little effect.
    This is NOT eye-gaze tracking.
    """
    a, b = np.array(points[EYE_A], float), np.array(points[EYE_B], float)
    eye_mid = (a + b) / 2
    eye_vec = b - a
    eye_dist = float(np.linalg.norm(eye_vec))
    if eye_dist < 1e-6:
        return None
    x_axis = eye_vec / eye_dist
    y_axis = np.array([-x_axis[1], x_axis[0]])
    mouth_mid = (np.array(points[MOUTH_A], float) + np.array(points[MOUTH_B], float)) / 2
    mouth_y = float(np.dot(mouth_mid - eye_mid, y_axis))
    if abs(mouth_y) < 1e-6:
        return None
    nose = np.array(points[NOSE_TIP], float) - eye_mid
    return float(np.dot(nose, x_axis)) / eye_dist, float(np.dot(nose, y_axis)) / mouth_y


class PhoneDetector:
    """YOLOX (Apache-2.0) run through OpenCV's DNN module on the CPU."""

    def __init__(self, model_path, confidence):
        self.confidence = confidence
        self.net = None
        path = Path(model_path)
        if not path.is_file():
            log.warning("Phone model not found at %s; phone detection is disabled. "
                        "Run: python scripts/download_models.py", path)
            return
        try:
            # Reading bytes avoids OpenCV failing on non-ASCII Windows paths.
            self.net = cv2.dnn.readNetFromONNX(np.frombuffer(path.read_bytes(), np.uint8))
        except (cv2.error, OSError) as exc:
            log.error("Could not load phone model: %s", exc)

    @property
    def available(self):
        return self.net is not None

    def raw_detections(self, image):
        """Return (boxes_xyxy_pixels, scores[N, 80]) decoded from the network output."""
        h, w = image.shape[:2]
        scale = min(YOLOX_INPUT / h, YOLOX_INPUT / w)
        resized = cv2.resize(image, (int(w * scale), int(h * scale)))
        canvas = np.full((YOLOX_INPUT, YOLOX_INPUT, 3), 114, np.uint8)
        canvas[: resized.shape[0], : resized.shape[1]] = resized
        self.net.setInput(canvas.transpose(2, 0, 1)[None].astype(np.float32))
        output = self.net.forward()[0].copy()

        grids, strides = [], []
        for stride in (8, 16, 32):
            size = YOLOX_INPUT // stride
            xs, ys = np.meshgrid(np.arange(size), np.arange(size))
            grids.append(np.stack((xs, ys), 2).reshape(-1, 2))
            strides.append(np.full((size * size, 1), stride))
        grids, strides = np.concatenate(grids), np.concatenate(strides)
        centers = (output[:, :2] + grids) * strides
        sizes = np.exp(output[:, 2:4]) * strides
        boxes = np.concatenate((centers - sizes / 2, centers + sizes / 2), 1) / scale
        scores = output[:, 4:5] * output[:, 5:]
        return boxes, scores

    def detect(self, image):
        if not self.available:
            return []
        h, w = image.shape[:2]
        boxes, scores = self.raw_detections(image)
        phone_scores = scores[:, PHONE_CLASS_ID]
        keep = phone_scores >= self.confidence
        if not keep.any():
            return []
        xywh = [[float(x1), float(y1), float(x2 - x1), float(y2 - y1)] for x1, y1, x2, y2 in boxes[keep]]
        conf = phone_scores[keep].astype(float).tolist()
        chosen = cv2.dnn.NMSBoxes(xywh, conf, self.confidence, 0.45)
        results = []
        for i in np.array(chosen).reshape(-1):
            x, y, bw, bh = xywh[i]
            results.append({"box": _clip_box(x / w, y / h, bw / w, bh / h),
                            "confidence": round(conf[i], 3)})
        return results


def _clip_box(x, y, w, h):
    x1, y1 = min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0)
    x2, y2 = min(max(x + w, 0.0), 1.0), min(max(y + h, 0.0), 1.0)
    return [round(x1, 4), round(y1, 4), round(x2 - x1, 4), round(y2 - y1, 4)]


class Detector:
    """Face detection + head geometry (MediaPipe) and phone detection (YOLOX)."""

    def __init__(self, config):
        import mediapipe as mp  # imported here so tests can run with a fake detector

        self.low_light_level = config["LOW_LIGHT_LEVEL"]
        self._lock = threading.Lock()  # MediaPipe graphs are not thread-safe
        self._faces = mp.solutions.face_detection.FaceDetection(
            model_selection=1, min_detection_confidence=config["FACE_CONFIDENCE"])
        self._mesh = mp.solutions.face_mesh.FaceMesh(
            static_image_mode=True, max_num_faces=1, min_detection_confidence=0.5)
        self.phone = PhoneDetector(config["PHONE_MODEL_PATH"], config["PHONE_CONFIDENCE"])

    @property
    def phone_available(self):
        return self.phone.available

    def process(self, image):
        """Analyse one BGR image."""
        started = time.perf_counter()
        result = FrameResult()
        result.brightness = float(cv2.cvtColor(image, cv2.COLOR_BGR2GRAY).mean())
        result.low_light = result.brightness < self.low_light_level
        rgb = cv2.cvtColor(image, cv2.COLOR_BGR2RGB)
        with self._lock:
            found = self._faces.process(rgb).detections or []
            for det in found:
                box = det.location_data.relative_bounding_box
                result.faces.append({
                    "box": _clip_box(box.xmin, box.ymin, box.width, box.height),
                    "confidence": round(float(det.score[0]), 3)})
            if len(result.faces) == 1:
                result.head = self._head_pose(rgb, result.faces[0]["box"])
            result.phones = self.phone.detect(image)
        result.inference_ms = (time.perf_counter() - started) * 1000
        return result

    def _head_pose(self, rgb, box):
        """Run Face Mesh on a padded face crop (more reliable for small faces)."""
        h, w = rgb.shape[:2]
        x, y, bw, bh = box
        pad = 0.35
        x1, y1 = max(int((x - bw * pad) * w), 0), max(int((y - bh * pad) * h), 0)
        x2, y2 = min(int(math.ceil((x + bw * (1 + pad)) * w)), w), min(int(math.ceil((y + bh * (1 + pad)) * h)), h)
        if x2 - x1 < 40 or y2 - y1 < 40:
            return None
        crop = np.ascontiguousarray(rgb[y1:y2, x1:x2])
        meshes = self._mesh.process(crop).multi_face_landmarks
        if not meshes:
            return None
        ch, cw = crop.shape[:2]
        marks = meshes[0].landmark
        return head_ratios({i: (marks[i].x * cw, marks[i].y * ch)
                            for i in (NOSE_TIP, EYE_A, EYE_B, MOUTH_A, MOUTH_B)})
