"""HTML pages and the JSON API. See README.md for the endpoint reference."""
import re
from datetime import date
from urllib.parse import urlsplit

import cv2
import numpy as np
from flask import Blueprint, Response, current_app, jsonify, render_template, request

from . import analytics, database as db
from .event_engine import EVENT_TYPES
from .report import build_report
from .session_service import ServiceError

bp = Blueprint("proctor", __name__)

LOCAL_HOSTS = {"127.0.0.1", "localhost"}
CSRF_HEADER = "X-Proctor-Request"


def service():
    return current_app.extensions["proctor"]


@bp.before_app_request
def guard():
    # Reject foreign Host headers (DNS rebinding) and cross-site writes (CSRF).
    if urlsplit("//" + request.host).hostname not in LOCAL_HOSTS:
        return jsonify(error="This app only serves local requests."), 403
    if request.method in ("POST", "PATCH", "DELETE") and request.headers.get(CSRF_HEADER) != "1":
        return jsonify(error=f"Missing {CSRF_HEADER} header."), 403


@bp.after_app_request
def headers(response):
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; media-src 'self' blob:; img-src 'self' data: blob:; "
        "style-src 'self' 'unsafe-inline'")
    if request.path.startswith("/api/"):
        response.headers["Cache-Control"] = "no-store"
    return response


@bp.app_errorhandler(ServiceError)
def service_error(exc):
    return jsonify(error=str(exc)), exc.status


@bp.app_errorhandler(404)
def not_found(_):
    return jsonify(error="Not found."), 404


@bp.app_errorhandler(405)
def bad_method(_):
    return jsonify(error="Method not allowed."), 405


@bp.app_errorhandler(413)
def too_large(_):
    return jsonify(error="Request is too large."), 413


def json_body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise ServiceError("Request body must be a JSON object.")
    return data


def filters():
    """Validate the query-string filters shared by events, analytics and CSV."""
    args = request.args
    result = {}
    session_id = args.get("session_id")
    if session_id:
        if not re.fullmatch(r"[0-9a-f]{12}", session_id):
            raise ServiceError("Invalid session_id.")
        result["session_id"] = session_id
    event_type = args.get("event_type")
    if event_type:
        if event_type not in EVENT_TYPES:
            raise ServiceError("Unknown event_type.")
        result["event_type"] = event_type
    for key in ("date_from", "date_to"):
        value = args.get(key)
        if value:
            try:
                result[key] = date.fromisoformat(value).isoformat()
            except ValueError:
                raise ServiceError(f"{key} must be YYYY-MM-DD.") from None
    try:
        offset = int(args.get("tz_offset", 0))
    except ValueError:
        raise ServiceError("tz_offset must be minutes.") from None
    if not -840 <= offset <= 840:
        raise ServiceError("tz_offset is out of range.")
    result["tz_offset"] = offset
    result["include_synthetic"] = args.get("include_synthetic", "1") != "0"
    return result


# ---- pages ---------------------------------------------------------
@bp.get("/")
def index():
    return render_template("index.html")


@bp.get("/monitor")
def monitor():
    return render_template("monitor.html", settings=current_app.config["MIN_DURATION"])


@bp.get("/dashboard")
def dashboard():
    return render_template("dashboard.html", event_types=EVENT_TYPES)


# ---- API -----------------------------------------------------------
@bp.get("/api/health")
def health():
    return jsonify(status="ok", phone_detection=service().detector.phone_available)


@bp.route("/api/sessions", methods=["GET", "POST"])
def sessions():
    if request.method == "GET":
        return jsonify(db.list_sessions(service().path))
    data = json_body()
    session = service().create(data.get("label", ""), data.get("mode"), data.get("consent"))
    return jsonify(session), 201


@bp.route("/api/sessions/<session_id>", methods=["GET", "DELETE"])
def session_detail(session_id):
    if request.method == "DELETE":
        service().delete(session_id)
        return jsonify(deleted=session_id)
    session = service().get(session_id)
    session["events"] = db.list_events(service().path, session_id=session_id)
    return jsonify(session)


@bp.post("/api/sessions/<session_id>/start")
def start(session_id):
    return jsonify(service().start(session_id))


@bp.post("/api/sessions/<session_id>/stop")
def stop(session_id):
    data = request.get_json(silent=True)
    return jsonify(service().stop(session_id, data.get("t") if isinstance(data, dict) else None))


@bp.post("/api/sessions/<session_id>/frames")
def frame(session_id):
    """multipart/form-data: `frame` (JPEG) and `t` (seconds). The image stays in memory."""
    upload = request.files.get("frame")
    if upload is None:
        raise ServiceError("Missing 'frame' file.")
    raw = upload.read()
    if not raw.startswith(b"\xff\xd8"):
        raise ServiceError("frame must be a JPEG image.", 415)
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None or max(image.shape[:2]) > 1920:
        raise ServiceError("frame could not be decoded or is larger than 1920 px.", 415)
    return jsonify(service().process_frame(session_id, image, request.form.get("t")))


@bp.post("/api/sessions/<session_id>/camera")
def camera(session_id):
    data = json_body()
    if data.get("status") not in ("lost", "restored"):
        raise ServiceError("status must be 'lost' or 'restored'.")
    service().camera_status(session_id, data.get("t"), data["status"] == "lost")
    return jsonify(ok=True)


@bp.get("/api/events")
def events():
    status = request.args.get("review_status")
    if status and status not in db.REVIEW_STATUSES:
        raise ServiceError("Unknown review_status.")
    return jsonify(db.list_events(service().path, review_status=status, **filters()))


@bp.patch("/api/events/<int:event_id>/review")
def review(event_id):
    data = json_body()
    status, note = data.get("status"), data.get("note")
    if status not in db.REVIEW_STATUSES:
        raise ServiceError("status must be pending, reviewed or dismissed.")
    if note is not None and (not isinstance(note, str) or len(note) > 500):
        raise ServiceError("note must be text of at most 500 characters.")
    if event_id > 2**62 or not db.set_review(service().path, event_id, status, note):
        raise ServiceError("Event not found.", 404)
    return jsonify(id=event_id, status=status)


@bp.get("/api/analytics")
def analytics_summary():
    return jsonify(analytics.summarize(service().path, **filters()))


def _download(data, mimetype, filename):
    return Response(data, mimetype=mimetype,
                    headers={"Content-Disposition": f"attachment; filename={filename}"})


@bp.get("/api/export/events.csv")
def export_filtered():
    return _download(analytics.events_csv(service().path, **filters()), "text/csv", "events.csv")


@bp.get("/api/sessions/<session_id>/export.csv")
def export_csv(session_id):
    service().get(session_id)
    return _download(analytics.events_csv(service().path, session_id=session_id),
                     "text/csv", f"session_{session_id}.csv")


@bp.get("/api/sessions/<session_id>/report.pdf")
def export_pdf(session_id):
    session = service().get(session_id)
    events_ = db.list_events(service().path, session_id=session_id)
    return _download(build_report(session, events_), "application/pdf", f"report_{session_id}.pdf")
