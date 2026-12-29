import io

import pytest

from proctor.detector import FrameResult

FACE = {"box": [0.3, 0.3, 0.2, 0.2], "confidence": 0.9}


def new_session(client, start=True, **body):
    response = client.post("/api/sessions", json={"mode": "webcam", "consent": True, **body})
    assert response.status_code == 201
    sid = response.get_json()["id"]
    if start:
        assert client.post(f"/api/sessions/{sid}/start").status_code == 200
    return sid


def send(client, sid, jpeg, t):
    return client.post(f"/api/sessions/{sid}/frames", data={"t": str(t), "frame": (io.BytesIO(jpeg), "f.jpg")},
                       content_type="multipart/form-data")


@pytest.mark.parametrize("body", [
    {"mode": "webcam"}, {"mode": "webcam", "consent": "yes"}, {"mode": "cctv", "consent": True},
    {"mode": "webcam", "consent": True, "label": "x" * 41}, {"mode": "webcam", "consent": True, "label": 5},
])
def test_create_validation(client, body):
    assert client.post("/api/sessions", json=body).status_code == 400


def test_non_json_body_is_rejected(client):
    assert client.post("/api/sessions", data="nope").status_code == 400


def test_writes_need_the_csrf_header(app):
    response = app.test_client().post("/api/sessions", json={"mode": "webcam", "consent": True})
    assert response.status_code == 403


def test_foreign_host_is_rejected(client):
    assert client.get("/api/sessions", headers={"Host": "evil.example"}).status_code == 403


def test_pages_render(client):
    for url in ("/", "/monitor", "/dashboard", "/api/health"):
        assert client.get(url).status_code == 200, url


def test_full_session_flow(client, detector, jpeg):
    sid = new_session(client, label="Candidate-1")
    detector.result = FrameResult(brightness=120)          # no face
    for i in range(17):                                    # 0 to 8 s
        assert send(client, sid, jpeg, i * 0.5).status_code == 200
    stopped = client.post(f"/api/sessions/{sid}/stop", json={"t": 8}).get_json()
    assert stopped["status"] == "stopped" and stopped["duration_seconds"] == 8
    events = client.get(f"/api/sessions/{sid}").get_json()["events"]
    assert [(e["event_type"], e["duration_seconds"]) for e in events] == [("no_face", 8.0)]

    event_id = events[0]["id"]
    assert client.patch(f"/api/events/{event_id}/review", json={"status": "reviewed"}).status_code == 200
    assert client.get("/api/events?review_status=reviewed").get_json()[0]["id"] == event_id
    assert b"no_face" in client.get(f"/api/sessions/{sid}/export.csv").data
    pdf = client.get(f"/api/sessions/{sid}/report.pdf")
    assert pdf.mimetype == "application/pdf" and pdf.data.startswith(b"%PDF")
    assert client.get("/api/analytics").get_json()["totals"]["events"] == 1
    assert client.delete(f"/api/sessions/{sid}").status_code == 200
    assert client.get(f"/api/sessions/{sid}").status_code == 404


def test_low_light_is_not_flagged(client, detector, jpeg):
    sid = new_session(client)
    detector.result = FrameResult(brightness=5, low_light=True)
    for i in range(20):
        send(client, sid, jpeg, i * 0.5)
    assert client.get(f"/api/sessions/{sid}").get_json()["events"] == []


def test_head_away_after_calibration(client, detector, jpeg):
    sid = new_session(client)
    detector.result = FrameResult(faces=[FACE], head=(0.0, 0.55), brightness=120)
    for i in range(10):
        send(client, sid, jpeg, i * 0.5)
    detector.result = FrameResult(faces=[FACE], head=(0.5, 0.55), brightness=120)
    for i in range(10, 20):
        last = send(client, sid, jpeg, i * 0.5).get_json()
    assert last["head"]["status"] == "away" and last["active"] == ["head_away"]


def test_camera_loss_is_recorded(client):
    sid = new_session(client)
    url = f"/api/sessions/{sid}/camera"
    assert client.post(url, json={"t": 3, "status": "lost"}).status_code == 200
    assert client.post(url, json={"t": 9, "status": "restored"}).status_code == 200
    event = client.get(f"/api/sessions/{sid}").get_json()["events"][0]
    assert (event["event_type"], event["duration_seconds"]) == ("camera_unavailable", 6.0)
    assert client.post(url, json={"t": 10, "status": "maybe"}).status_code == 400


@pytest.mark.parametrize("t", ["abc", "-1", "nan", "inf", ""])
def test_frame_time_validation(client, jpeg, t):
    assert send(client, new_session(client), jpeg, t).status_code == 400


def test_frame_validation_and_state(client, jpeg):
    sid = new_session(client, start=False)
    assert send(client, sid, jpeg, 0).status_code == 409           # not started
    assert client.post(f"/api/sessions/{sid}/start").status_code == 200
    assert client.post(f"/api/sessions/{sid}/start").status_code == 409
    assert send(client, sid, b"not an image", 0).status_code == 415
    assert send(client, sid, b"\xff\xd8broken", 0).status_code == 415
    assert client.post(f"/api/sessions/{sid}/frames").status_code == 400
    assert send(client, sid, jpeg, 5).status_code == 200
    assert send(client, sid, jpeg, 4).status_code == 409           # time went backwards


@pytest.mark.parametrize("url", [
    "/api/analytics?date_from=yesterday", "/api/analytics?event_type=cheating",
    "/api/analytics?tz_offset=abc", "/api/events?session_id=../x", "/api/events?review_status=guilty",
])
def test_filter_validation(client, url):
    assert client.get(url).status_code == 400


def test_review_validation(client):
    assert client.patch("/api/events/1/review", json={"status": "guilty"}).status_code == 400
    assert client.patch("/api/events/1/review", json={"status": "reviewed"}).status_code == 404


def test_restart_closes_interrupted_sessions(app, client, detector):
    from proctor import create_app
    sid = new_session(client)
    again = create_app({"DATABASE": app.config["DATABASE"]}, detector=detector)
    assert again.test_client().get(f"/api/sessions/{sid}").get_json()["status"] == "stopped"
