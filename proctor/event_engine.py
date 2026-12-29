"""Turns noisy per-frame observations into debounced events. Pure Python, no I/O.

All times are seconds from the start of the session (or of the demo video).
An observation is True (condition seen), False (not seen) or None (cannot tell).
"""
from dataclasses import dataclass

EVENT_TYPES = {
    "no_face": "No face visible",
    "multiple_faces": "Multiple faces visible",
    "head_away": "Head turned away from screen (approx.)",
    "phone_visible": "Mobile phone visible",
    "camera_unavailable": "Camera disconnected or unavailable",
}


@dataclass
class Event:
    type: str
    start: float
    confidence: float = None
    duration: float = None   # None while the event is still open
    db_id: int = None


class _Track:
    def __init__(self):
        self.since = None       # when the condition started (pending)
        self.open = None        # open Event
        self.last_true = None
        self.best = None        # highest confidence seen
        self.blocked_until = 0.0


class EventEngine:
    def __init__(self, min_durations, cooldown=5.0, release_grace=1.0, max_gap=3.0):
        self.min_durations = dict(min_durations)
        self.cooldown = cooldown
        self.release_grace = release_grace
        self.max_gap = max_gap
        self.tracks = {name: _Track() for name in EVENT_TYPES}
        self.last_t = None

    def update(self, t, observations):
        """Process one frame.

        `observations` maps event type -> (state, confidence). Returns a list of
        ("open" | "close", Event) changes.
        """
        changes = []
        if self.last_t is not None and t - self.last_t > self.max_gap:
            # Frames stopped arriving: never count unobserved time.
            for name in self.tracks:
                if name != "camera_unavailable":
                    changes += self._finish(name)
        self.last_t = t
        for name, (state, confidence) in observations.items():
            changes += self._step(name, t, state, confidence)
        return changes

    def _step(self, name, t, state, confidence):
        track = self.tracks[name]
        if state is True:
            if track.open is None and t < track.blocked_until:
                return []  # cooldown: suppress duplicates
            track.last_true = t
            if track.since is None:
                track.since = t
                track.best = None
            if confidence is not None:
                track.best = max(confidence, track.best or 0.0)
            if track.open is None:
                if t - track.since >= self.min_durations[name]:
                    track.open = Event(name, track.since, track.best)
                    return [("open", track.open)]
            else:
                track.open.confidence = track.best
            return []
        if track.open is None:
            track.since = None  # pending condition must be continuous
            return []
        if t - track.last_true > self.release_grace:
            return self._finish(name)
        return []

    def _finish(self, name):
        track = self.tracks[name]
        event, track.open, track.since = track.open, None, None
        if event is None:
            return []
        event.duration = round(max(track.last_true - event.start, 0.0), 2)
        track.blocked_until = track.last_true + self.cooldown
        return [("close", event)]

    def camera(self, t, lost):
        """Camera state is reported directly by the browser, not inferred from frames."""
        name = "camera_unavailable"
        track = self.tracks[name]
        if lost:
            changes = []
            for other in self.tracks:
                if other != name:
                    changes += self._finish(other)
            return changes + self._step(name, t, True, None)
        if track.open is None:
            return []
        track.last_true = t
        return self._finish(name)

    def close_all(self, t):
        """Close open events when the session stops."""
        camera = self.tracks["camera_unavailable"]
        if camera.open is not None:
            camera.last_true = max(t, camera.last_true)
        changes = []
        for name in self.tracks:
            changes += self._finish(name)
        return changes
