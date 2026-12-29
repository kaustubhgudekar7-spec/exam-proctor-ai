"""Insert clearly labelled SYNTHETIC sessions so the dashboard can be demonstrated.

    python scripts/seed_demo.py           # add samples (replaces earlier samples)
    python scripts/seed_demo.py --remove  # remove samples only
"""
import argparse
import random
import sys
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import Config                 # noqa: E402
from proctor import database as db        # noqa: E402

TYPES = ["no_face", "multiple_faces", "head_away", "phone_visible", "camera_unavailable"]


def remove(path):
    ids = [s["id"] for s in db.list_sessions(path) if s["mode"] == "synthetic"]
    for session_id in ids:
        db.delete_session(path, session_id)
    return len(ids)


def seed(path, count=6, seed_value=42):
    rng = random.Random(seed_value)
    db.init_db(path)
    remove(path)
    now = datetime.now(timezone.utc)
    for index in range(count):
        session_id = uuid.uuid4().hex[:12]
        started = now - timedelta(days=count - index, minutes=rng.randint(0, 300))
        duration = rng.randint(8, 30) * 60
        db.create_session(path, session_id, f"SYNTHETIC-{index + 1:02d}", "synthetic")
        db.start_session(path, session_id, db.iso(started))
        for offset in sorted(rng.sample(range(20, duration - 20), rng.randint(3, 10))):
            kind = rng.choices(TYPES, weights=[3, 1, 5, 1, 0.3])[0]
            event_id = db.add_event(
                path, session_id, kind, offset, round(rng.uniform(1.5, 12), 1),
                None if kind in ("no_face", "camera_unavailable") else round(rng.uniform(0.55, 0.95), 2))
            status = rng.choices(db.REVIEW_STATUSES, weights=[5, 3, 2])[0]
            db.set_review(path, event_id, status)
        db.stop_session(path, session_id, duration, db.iso(started + timedelta(seconds=duration)))
    return count


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args()
    db.init_db(Config.DATABASE)
    if args.remove:
        print(f"Removed {remove(Config.DATABASE)} synthetic sessions.")
    else:
        print(f"Added {seed(Config.DATABASE)} SYNTHETIC sessions to {Config.DATABASE}")
