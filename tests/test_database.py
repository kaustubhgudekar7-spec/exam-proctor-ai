import sqlite3

import pytest

from proctor import analytics, database as db


@pytest.fixture
def path(tmp_path):
    target = str(tmp_path / "d.db")
    db.init_db(target)
    return target


def make_session(path, sid="abc123abc123", label="C-1", started="2026-01-01T20:00:00.000Z"):
    db.create_session(path, sid, label, "webcam")
    db.start_session(path, sid, started)
    return sid


def test_init_is_repeatable(path):
    db.init_db(path)
    assert db.list_sessions(path) == []


def test_event_gets_pending_review_and_timestamp(path):
    sid = make_session(path)
    db.add_event(path, sid, "head_away", 90)
    event = db.list_events(path)[0]
    assert event["review_status"] == "pending"
    assert event["occurred_at"] == "2026-01-01T20:01:30.000Z"


def test_review_update_and_validation(path):
    event_id = db.add_event(path, make_session(path), "no_face", 1)
    assert db.set_review(path, event_id, "dismissed", "person dropped a pen")
    assert db.list_events(path)[0]["review_status"] == "dismissed"
    assert not db.set_review(path, 999, "reviewed")
    with pytest.raises(ValueError):
        db.set_review(path, event_id, "guilty")


def test_delete_cascades(path):
    sid = make_session(path)
    db.add_event(path, sid, "no_face", 1)
    assert db.delete_session(path, sid)
    with db.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM reviews").fetchone()[0] == 0


def test_unknown_event_type_is_rejected(path):
    with pytest.raises(sqlite3.IntegrityError):
        db.add_event(path, make_session(path), "cheating", 1)


def test_injection_text_is_stored_as_data(path):
    make_session(path, label="x'); DROP TABLE sessions;--")
    assert db.list_sessions(path)[0]["label"].startswith("x')")


def test_date_filter_uses_viewer_timezone(path):
    db.add_event(path, make_session(path), "no_face", 0)   # 20:00 UTC = 01:30 next day in IST
    assert db.list_events(path, date_from="2026-01-02", tz_offset=330)
    assert not db.list_events(path, date_from="2026-01-02", tz_offset=0)


def test_analytics_summary_and_rate(path):
    sid = make_session(path)
    db.add_event(path, sid, "no_face", 5, 4.0)
    db.add_event(path, sid, "head_away", 50)
    db.stop_session(path, sid, 120)
    data = analytics.summarize(path)
    assert data["totals"] == {"sessions": 1, "monitored_seconds": 120.0, "events": 2, "events_per_minute": 1.0}
    assert data["timeline"][1]["duration_seconds"] is None


def test_analytics_empty_database(path):
    data = analytics.summarize(path)
    assert data["totals"]["events"] == 0
    assert data["totals"]["events_per_minute"] is None
    assert data["timeline"] == []


def test_csv_neutralises_formulas(path):
    db.add_event(path, make_session(path, label="=HYPERLINK(1)"), "no_face", 1)
    assert "'=HYPERLINK(1)" in analytics.events_csv(path)
