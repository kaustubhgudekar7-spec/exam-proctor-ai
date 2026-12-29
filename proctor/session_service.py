"""Session lifecycle: connects the detector, the event engine and the database."""
import logging
import statistics
import threading
import uuid

from . import database as db
from .event_engine import EVENT_TYPES, EventEngine

log = logging.getLogger(__name__)

MAX_SESSION_SECONDS = 24 * 3600


class ServiceError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


class LiveState:
    """In-memory state of one active session."""

    def __init__(self, config):
        self.engine = EventEngine(config["MIN_DURATION"], config["COOLDOWN"],
                                  config["RELEASE_GRACE"], config["MAX_FRAME_GAP"])
        self.lock = threading.Lock()
        self.calibration = []
        self.neutral = None
        self.last_t = 0.0
        self.frames = 0
        self.stopped = False


class SessionService:
    def __init__(self, config, detector):
        self.config = config
        self.detector = detector
        self.path = config["DATABASE"]
        self.live = {}

    # ---- lifecycle -------------------------------------------------
    def create(self, label, mode, consent):
        if consent is not True:
            raise ServiceError("Consent is required before monitoring.")
        if mode not in ("webcam", "video"):
            raise ServiceError("mode must be 'webcam' or 'video'.")
        if not isinstance(label, str) or len(label.strip()) > 40:
            raise ServiceError("label must be text of at most 40 characters.")
        session_id = uuid.uuid4().hex[:12]
        db.create_session(self.path, session_id, label.strip(), mode)
        return self.get(session_id)

    def get(self, session_id):
        session = db.get_session(self.path, session_id)
        if session is None:
            raise ServiceError("Session not found.", 404)
        return session

    def start(self, session_id):
        self.get(session_id)
        if not db.start_session(self.path, session_id):
            raise ServiceError("Only a new session can be started.", 409)
        self.live[session_id] = LiveState(self.config)
        log.info("Session %s started", session_id)
        return self.get(session_id)

    def stop(self, session_id, t=None):
        self.get(session_id)
        live = self.live.pop(session_id, None)
        duration = None
        if live:
            with live.lock:
                live.stopped = True
                duration = live.last_t if t is None else max(self._check_time(t), live.last_t)
                self._persist(session_id, live.engine.close_all(duration))
        db.stop_session(self.path, session_id, duration)
        log.info("Session %s stopped", session_id)
        return self.get(session_id)

    def delete(self, session_id):
        self.get(session_id)
        live = self.live.pop(session_id, None)
        if live:
            with live.lock:  # wait for an in-flight frame
                live.stopped = True
        db.delete_session(self.path, session_id)
        log.info("Session %s deleted", session_id)

    def close_interrupted(self):
        """Sessions left 'active' by a crash or restart can no longer receive frames."""
        for session_id in db.active_session_ids(self.path):
            for event in db.list_events(self.path, session_id=session_id):
                if event["duration_seconds"] is None:
                    db.close_event(self.path, event["id"], 0.0, event["confidence"])
            db.stop_session(self.path, session_id)

    # ---- frames ----------------------------------------------------
    def process_frame(self, session_id, image, t):
        live = self._live(session_id)
        t = self._check_time(t)
        with live.lock:
            self._check_open(live, t)
            result = self.detector.process(image)
            observations, head_state = self.observe(live, result)
            changes = live.engine.update(t, observations)
            self._persist(session_id, changes)
            live.last_t = t
            live.frames += 1
            db.update_progress(self.path, session_id, t, live.frames)
        return {
            "faces": result.faces,
            "phones": result.phones,
            "head": head_state,
            "low_light": result.low_light,
            "inference_ms": round(result.inference_ms, 1),
            "active": [n for n, tr in live.engine.tracks.items() if tr.open],
            "new_events": [e.db_id for kind, e in changes if kind == "open"],
        }

    def camera_status(self, session_id, t, lost):
        live = self._live(session_id)
        t = self._check_time(t)
        with live.lock:
            self._check_open(live, t)
            self._persist(session_id, live.engine.camera(t, lost))
            live.last_t = t
            db.update_progress(self.path, session_id, t, live.frames)

    def _live(self, session_id):
        live = self.live.get(session_id)
        if live is None:
            self.get(session_id)
            raise ServiceError("Session is not active.", 409)
        return live

    @staticmethod
    def _check_time(t):
        try:
            t = float(t)
        except (TypeError, ValueError):
            raise ServiceError("t must be a number of seconds.") from None
        if not 0 <= t <= MAX_SESSION_SECONDS:  # also rejects NaN and infinity
            raise ServiceError("t is out of range.")
        return t

    @staticmethod
    def _check_open(live, t):
        if live.stopped:
            raise ServiceError("Session is not active.", 409)
        if t < live.last_t:
            raise ServiceError("t must not go backwards.", 409)

    def observe(self, live, result):
        """Convert detector output into tri-state observations."""
        faces, phones = result.faces, result.phones
        count = len(faces)
        best_face = max((f["confidence"] for f in faces), default=None)

        # In poor light an empty result means "cannot tell", not "absent".
        no_face = None if (count == 0 and result.low_light) else count == 0
        multiple = True if count > 1 else (None if result.low_light else False)
        head_away, head_state = self._head(live, result)
        phone = True if phones else (None if result.low_light or not self.detector.phone_available else False)

        observations = {
            "no_face": (no_face, None),
            "multiple_faces": (multiple, sorted(f["confidence"] for f in faces)[-2] if count > 1 else None),
            "head_away": (head_away, best_face if head_away else None),
            "phone_visible": (phone, max((p["confidence"] for p in phones), default=None)),
        }
        return observations, head_state

    def _head(self, live, result):
        if result.head is None:
            return None, {"status": "unknown"}
        yaw, pitch = result.head
        if live.neutral is None:
            live.calibration.append((yaw, pitch))
            needed = self.config["CALIBRATION_FRAMES"]
            if len(live.calibration) < needed:
                return None, {"status": "calibrating", "progress": len(live.calibration) / needed}
            # Median resists a few odd frames; clamping limits a bad calibration.
            yaw0 = statistics.median(v[0] for v in live.calibration)
            pitch0 = statistics.median(v[1] for v in live.calibration)
            live.neutral = (min(max(yaw0, -0.15), 0.15), min(max(pitch0, 0.35), 0.8))
        d_yaw, d_pitch = yaw - live.neutral[0], pitch - live.neutral[1]
        away = (abs(d_yaw) > self.config["HEAD_YAW_THRESHOLD"]
                or abs(d_pitch) > self.config["HEAD_PITCH_THRESHOLD"])
        return away, {"status": "away" if away else "forward",
                      "yaw": round(d_yaw, 2), "pitch": round(d_pitch, 2)}

    def _persist(self, session_id, changes):
        for kind, event in changes:
            if kind == "open":
                event.db_id = db.add_event(self.path, session_id, event.type,
                                           round(event.start, 2), None, event.confidence)
                log.info("Session %s: %s", session_id, EVENT_TYPES[event.type])
            else:
                db.close_event(self.path, event.db_id, event.duration, event.confidence)
