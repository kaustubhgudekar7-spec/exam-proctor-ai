import pytest

from config import Config
from proctor.event_engine import EventEngine


def engine(**kwargs):
    return EventEngine(Config.MIN_DURATION, **{"cooldown": 5, "release_grace": 1, "max_gap": 3, **kwargs})


def run(eng, start, end, state, name="no_face", confidence=None, step=0.5):
    changes, t = [], start
    while t <= end + 1e-9:
        changes += eng.update(t, {name: (state, confidence)})
        t += step
    return changes


def test_short_condition_is_ignored():
    eng = engine()
    assert run(eng, 0, 2.5, True) == []
    assert run(eng, 3, 6, False) == []


def test_sustained_condition_opens_exactly_one_event():
    eng = engine()
    changes = run(eng, 0, 20, True)
    assert [kind for kind, _ in changes] == ["open"]
    assert changes[0][1].start == 0


def test_duration_runs_from_first_to_last_positive_frame():
    eng = engine()
    run(eng, 10, 17, True)
    changes = run(eng, 17.5, 20, False)
    assert [(k, e.duration) for k, e in changes] == [("close", 7.0)]


def test_flicker_inside_grace_does_not_split_event():
    eng = engine()
    changes = run(eng, 0, 4, True) + run(eng, 4.5, 4.5, False) + run(eng, 5, 8, True)
    assert [k for k, _ in changes] == ["open"]


def test_interrupted_pending_condition_restarts():
    eng = engine()
    changes = run(eng, 0, 2, True) + run(eng, 2.5, 2.5, False) + run(eng, 3, 5, True)
    assert changes == []


def test_cooldown_suppresses_duplicate_alert():
    eng = engine()
    run(eng, 0, 4, True)
    run(eng, 4.5, 5.5, False)            # closes; blocked until 4 + 5 = 9
    assert run(eng, 6, 8.5, True) == []
    changes = run(eng, 9, 13, True)
    assert [k for k, _ in changes] == ["open"]
    assert changes[0][1].start == 9


def test_uncertain_frames_never_create_events():
    assert run(engine(), 0, 30, None) == []


def test_frame_gap_is_not_counted():
    eng = engine()
    run(eng, 0, 2, True)
    assert run(eng, 60, 61, True) == []   # pending time reset by the gap


def test_gap_closes_open_event_at_last_seen_time():
    eng = engine()
    run(eng, 0, 4, True)
    changes = eng.update(100, {"no_face": (True, None)})
    assert [(k, e.duration) for k, e in changes] == [("close", 4.0)]


def test_confidence_keeps_highest_value():
    eng = engine()
    run(eng, 0, 1, True, "phone_visible", 0.5)
    run(eng, 1.5, 2, True, "phone_visible", 0.9)
    changes = run(eng, 2.5, 4, False, "phone_visible")
    assert changes[0][1].confidence == 0.9


def test_camera_loss_is_immediate_and_closes_other_events():
    eng = engine()
    run(eng, 0, 4, True)
    changes = eng.camera(5, lost=True)
    assert [(k, e.type) for k, e in changes] == [("close", "no_face"), ("open", "camera_unavailable")]
    restored = eng.camera(12, lost=False)
    assert restored[0][1].duration == 7.0


def test_close_all_finishes_open_events():
    eng = engine()
    run(eng, 0, 6, True)
    changes = eng.close_all(6)
    assert changes[0][1].duration == pytest.approx(6.0)
    assert eng.close_all(7) == []
