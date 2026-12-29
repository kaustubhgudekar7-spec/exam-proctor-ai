"""pandas summaries and CSV export."""
import pandas as pd

from . import database as db
from .event_engine import EVENT_TYPES

CSV_COLUMNS = ["id", "session_id", "label", "mode", "event_type", "title", "occurred_at",
               "offset_seconds", "duration_seconds", "confidence", "review_status", "review_note"]
MIN_SECONDS_FOR_RATE = 60


def _rate(events, seconds):
    return round(events / (seconds / 60), 2) if seconds >= MIN_SECONDS_FOR_RATE else None


def summarize(path, session_id=None, event_type=None, date_from=None, date_to=None,
              tz_offset=0, include_synthetic=True):
    events = pd.DataFrame(
        db.list_events(path, session_id=session_id, event_type=event_type, date_from=date_from,
                       date_to=date_to, tz_offset=tz_offset, include_synthetic=include_synthetic),
        columns=CSV_COLUMNS)

    sessions = pd.DataFrame(db.list_sessions(path))
    if not sessions.empty:
        sessions = sessions[sessions["status"] != "created"]
        if session_id:
            sessions = sessions[sessions["id"] == session_id]
        if not include_synthetic:
            sessions = sessions[sessions["mode"] != "synthetic"]
        local = (pd.to_datetime(sessions["started_at"], utc=True, format="ISO8601")
                 + pd.Timedelta(minutes=tz_offset)).dt.strftime("%Y-%m-%d")
        sessions = sessions.assign(date=local)
        if date_from:
            sessions = sessions[sessions["date"] >= date_from]
        if date_to:
            sessions = sessions[sessions["date"] <= date_to]

    total_seconds = float(sessions["duration_seconds"].sum()) if not sessions.empty else 0.0
    by_type = events["event_type"].value_counts()
    by_review = events["review_status"].value_counts()

    history = []
    if not sessions.empty:
        event_dates = (pd.to_datetime(events["occurred_at"], utc=True, format="ISO8601")
                       + pd.Timedelta(minutes=tz_offset)).dt.strftime("%Y-%m-%d")
        counts = event_dates.value_counts()
        for date, group in sessions.groupby("date"):
            history.append({"date": date, "sessions": int(len(group)),
                            "events": int(counts.get(date, 0)),
                            "minutes": round(float(group["duration_seconds"].sum()) / 60, 1)})

    per_session = []
    if not sessions.empty:
        counts = events["session_id"].value_counts()
        for row in sessions.sort_values("started_at", ascending=False).to_dict("records"):
            n = int(counts.get(row["id"], 0))
            per_session.append({
                "id": row["id"], "label": row["label"], "mode": row["mode"],
                "started_at": row["started_at"], "duration_seconds": row["duration_seconds"],
                "events": n, "events_per_minute": _rate(n, row["duration_seconds"])})

    timeline = events[["offset_seconds", "event_type", "session_id", "duration_seconds", "occurred_at"]]
    return {
        "totals": {"sessions": int(len(sessions)), "monitored_seconds": round(total_seconds, 1),
                   "events": int(len(events)), "events_per_minute": _rate(len(events), total_seconds)},
        "by_type": [{"code": c, "title": t, "count": int(by_type.get(c, 0))} for c, t in EVENT_TYPES.items()],
        "review": {s: int(by_review.get(s, 0)) for s in db.REVIEW_STATUSES},
        "history": history,
        "sessions": per_session,
        # astype(object) keeps missing durations as JSON null rather than NaN
        "timeline": timeline.astype(object).where(pd.notna(timeline), None).to_dict("records"),
    }


def _safe_cell(value):
    """Stop spreadsheet apps treating user text as a formula."""
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def events_csv(path, **filters):
    frame = pd.DataFrame(db.list_events(path, **filters), columns=CSV_COLUMNS)
    for column in ("label", "review_note"):
        frame[column] = frame[column].map(_safe_cell)
    return frame.to_csv(index=False, lineterminator="\r\n")
