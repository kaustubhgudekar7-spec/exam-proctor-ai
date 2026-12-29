"""SQLite persistence. Every value is passed as a bound parameter.

Timestamps are stored as UTC ISO-8601 text (e.g. 2026-01-31T09:30:00.000Z).
"""
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .event_engine import EVENT_TYPES

REVIEW_STATUSES = ("pending", "reviewed", "dismissed")
MODES = ("webcam", "video", "synthetic")

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions (
    id               TEXT PRIMARY KEY,
    label            TEXT NOT NULL DEFAULT '',
    mode             TEXT NOT NULL CHECK (mode IN ('webcam','video','synthetic')),
    status           TEXT NOT NULL CHECK (status IN ('created','active','stopped')),
    created_at       TEXT NOT NULL,
    started_at       TEXT,
    ended_at         TEXT,
    duration_seconds REAL NOT NULL DEFAULT 0,
    frames_processed INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS event_types (
    code  TEXT PRIMARY KEY,
    title TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS events (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id       TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    event_type       TEXT NOT NULL REFERENCES event_types(code),
    occurred_at      TEXT NOT NULL,
    offset_seconds   REAL NOT NULL,
    duration_seconds REAL,
    confidence       REAL
);
CREATE TABLE IF NOT EXISTS reviews (
    event_id   INTEGER PRIMARY KEY REFERENCES events(id) ON DELETE CASCADE,
    status     TEXT NOT NULL DEFAULT 'pending' CHECK (status IN ('pending','reviewed','dismissed')),
    note       TEXT NOT NULL DEFAULT '',
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_events_session ON events(session_id);
CREATE INDEX IF NOT EXISTS idx_events_time ON events(occurred_at);
"""

EVENT_SELECT = """
SELECT e.id, e.session_id, s.label, s.mode, e.event_type, t.title, e.occurred_at,
       e.offset_seconds, e.duration_seconds, e.confidence,
       r.status AS review_status, r.note AS review_note
FROM events e
JOIN sessions s ON s.id = e.session_id
JOIN event_types t ON t.code = e.event_type
JOIN reviews r ON r.event_id = e.id
"""


def iso(moment):
    return moment.astimezone(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def parse_iso(text):
    return datetime.fromisoformat(text.replace("Z", "+00:00"))


def utc_now():
    return iso(datetime.now(timezone.utc))


@contextmanager
def connect(path):
    """One short-lived connection per operation: safe with Flask threads."""
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.execute("PRAGMA secure_delete = ON")
    try:
        with conn:
            yield conn
    finally:
        conn.close()


def init_db(path):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with connect(path) as conn:
        conn.executescript(SCHEMA)
        conn.executemany("INSERT OR IGNORE INTO event_types (code, title) VALUES (?, ?)",
                         EVENT_TYPES.items())


def create_session(path, session_id, label, mode):
    with connect(path) as conn:
        conn.execute("INSERT INTO sessions (id, label, mode, status, created_at) "
                     "VALUES (?, ?, ?, 'created', ?)", (session_id, label, mode, utc_now()))


def start_session(path, session_id, started_at=None):
    with connect(path) as conn:
        cur = conn.execute("UPDATE sessions SET status='active', started_at=? "
                           "WHERE id=? AND status='created'", (started_at or utc_now(), session_id))
        return cur.rowcount == 1


def update_progress(path, session_id, duration, frames):
    with connect(path) as conn:
        conn.execute("UPDATE sessions SET duration_seconds=MAX(duration_seconds, ?), "
                     "frames_processed=? WHERE id=?", (duration, frames, session_id))


def stop_session(path, session_id, duration=None, ended_at=None):
    with connect(path) as conn:
        conn.execute("UPDATE sessions SET status='stopped', ended_at=?, "
                     "duration_seconds=MAX(duration_seconds, ?) WHERE id=? AND status!='stopped'",
                     (ended_at or utc_now(), duration or 0, session_id))


def get_session(path, session_id):
    with connect(path) as conn:
        row = conn.execute("SELECT * FROM sessions WHERE id=?", (session_id,)).fetchone()
        return dict(row) if row else None


def list_sessions(path):
    query = """
        SELECT s.*, COUNT(e.id) AS event_count,
               COALESCE(SUM(r.status = 'pending'), 0) AS pending_count
        FROM sessions s
        LEFT JOIN events e ON e.session_id = s.id
        LEFT JOIN reviews r ON r.event_id = e.id
        GROUP BY s.id ORDER BY s.created_at DESC
    """
    with connect(path) as conn:
        return [dict(r) for r in conn.execute(query)]


def active_session_ids(path):
    with connect(path) as conn:
        return [r["id"] for r in conn.execute("SELECT id FROM sessions WHERE status='active'")]


def delete_session(path, session_id):
    with connect(path) as conn:
        return conn.execute("DELETE FROM sessions WHERE id=?", (session_id,)).rowcount == 1


def add_event(path, session_id, event_type, offset, duration=None, confidence=None, occurred_at=None):
    with connect(path) as conn:
        if occurred_at is None:
            row = conn.execute("SELECT started_at FROM sessions WHERE id=?", (session_id,)).fetchone()
            if row is None or row["started_at"] is None:
                raise ValueError("session has not started")
            occurred_at = iso(parse_iso(row["started_at"]) + timedelta(seconds=offset))
        cur = conn.execute(
            "INSERT INTO events (session_id, event_type, occurred_at, offset_seconds, "
            "duration_seconds, confidence) VALUES (?, ?, ?, ?, ?, ?)",
            (session_id, event_type, occurred_at, offset, duration, confidence))
        conn.execute("INSERT INTO reviews (event_id, updated_at) VALUES (?, ?)",
                     (cur.lastrowid, utc_now()))
        return cur.lastrowid


def close_event(path, event_id, duration, confidence):
    with connect(path) as conn:
        conn.execute("UPDATE events SET duration_seconds=?, confidence=? WHERE id=?",
                     (duration, confidence, event_id))


def list_events(path, session_id=None, event_type=None, review_status=None,
                date_from=None, date_to=None, tz_offset=0, include_synthetic=True):
    """Dates are YYYY-MM-DD in the viewer's local time; tz_offset is minutes east of UTC."""
    clauses, params = [], []
    modifier = f"{int(tz_offset):+d} minutes"
    if session_id:
        clauses.append("e.session_id = ?"); params.append(session_id)
    if event_type:
        clauses.append("e.event_type = ?"); params.append(event_type)
    if review_status:
        clauses.append("r.status = ?"); params.append(review_status)
    if date_from:
        clauses.append("date(e.occurred_at, ?) >= ?"); params += [modifier, date_from]
    if date_to:
        clauses.append("date(e.occurred_at, ?) <= ?"); params += [modifier, date_to]
    if not include_synthetic:
        clauses.append("s.mode != 'synthetic'")
    where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
    with connect(path) as conn:
        rows = conn.execute(EVENT_SELECT + where + " ORDER BY e.occurred_at, e.id", params)
        return [dict(r) for r in rows]


def set_review(path, event_id, status, note=None):
    if status not in REVIEW_STATUSES:
        raise ValueError("invalid review status")
    with connect(path) as conn:
        cur = conn.execute(
            "UPDATE reviews SET status=?, note=COALESCE(?, note), updated_at=? WHERE event_id=?",
            (status, note, utc_now(), event_id))
        return cur.rowcount == 1
