# Exam Proctor AI - Real-Time Exam Monitoring and Analytics System

A local web app that watches an **opt-in** exam session through a webcam (or a demo video),
records observable events, and gives a **human** proctor a dashboard and report to review them.

## Problem statement
A person supervising a remote exam cannot watch every moment. This project flags moments that may
deserve a second look, with time and duration, and leaves every judgement to a human.

It does **not** do facial recognition, identity matching, emotion inference, eye-gaze tracking,
automatic penalties or pass/fail verdicts.

## Features
- Consent-gated sessions with a random ID and an optional non-identifying label
- Events: no face, multiple faces, sustained head turn (approximation), mobile phone visible, camera unavailable
- Minimum durations, flicker tolerance, cooldowns, and "uncertain" handling for low light
- Live preview with boxes, event feed, timer and status; dark and light themes
- Analytics with filters by session, date and event type; charts with empty states
- Human review (pending / reviewed / dismissed) with notes
- PDF report, CSV export, session deletion
- Demo mode from a local video, plus clearly labelled synthetic sample data
- Evaluation script: precision, recall, F1, latency, FPS, false events by condition

## Technology stack
Python 3.11, Flask, OpenCV, MediaPipe (face detection and face mesh), YOLOX-Nano (ONNX, via OpenCV DNN),
SQLite, pandas, ReportLab, HTML/CSS/JavaScript, Chart.js, pytest.

## Architecture
```mermaid
flowchart LR
  subgraph Browser
    CAM[Webcam or local video] --> JS[monitor.js<br/>JPEG frames, max 4 FPS]
    UI[Live view and dashboard]
  end
  subgraph Flask["Flask on 127.0.0.1"]
    API[routes.py] --> SVC[session_service.py]
    SVC --> DET[detector.py<br/>MediaPipe + YOLOX]
    SVC --> ENG[event_engine.py<br/>durations, cooldown]
    SVC --> DB[(SQLite)]
    API --> AN[analytics.py<br/>pandas, CSV]
    API --> REP[report.py<br/>PDF]
    AN --> DB
  end
  JS -- POST frame + time --> API
  API -- boxes and events --> UI
```
Only the browser opens the camera, so the backend never competes for it. Details: [docs/architecture.md](docs/architecture.md).

## Folder structure
```
app.py  config.py  requirements.txt  pytest.ini
proctor/      detector, event_engine, session_service, database, analytics, report, routes
templates/    base, index, monitor, dashboard
static/       css, js, vendor (Chart.js)
scripts/      download_models, init_db, seed_demo, evaluate
evaluation/   manifest.csv, labels_example.csv
models/       README (weights are downloaded, not committed)
tests/        event engine, database, API, detector, evaluation
docs/         architecture, evaluation
```

## Setup (Windows 11, PowerShell)
Install **64-bit Python 3.11** and Git first. Keep the project in a path with only English characters.
```powershell
cd exam-proctor-ai
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
# If activation is blocked:  Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
python -m pip install --upgrade pip
pip install -r requirements.txt
python scripts/download_models.py
python scripts/init_db.py
python app.py
```
Open http://127.0.0.1:5000 in Chrome or Edge. Stop the server with `Ctrl+C`.
In VS Code choose *Python: Select Interpreter* and pick `.venv`.

**Troubleshooting:** if `import mediapipe` fails with a DLL error, install the Microsoft Visual C++
Redistributable (x64). Do not install `opencv-python` alongside `opencv-contrib-python`.

## Models and licenses
See [models/README.md](models/README.md). Face models ship inside MediaPipe (Apache-2.0).
YOLOX-Nano comes from the official YOLOX release (Apache-2.0) and is checksum-verified.
No model was trained for this project. Chart.js is MIT ([license](static/vendor/chart.js.LICENSE.md)).

## Demo workflow
1. `python scripts/seed_demo.py` adds sessions labelled **SYNTHETIC**.
2. `python app.py`, then open **Dashboard** to show filters, charts and review.
3. Open **Monitor**, tick consent, choose *Webcam* or *Demo: local video file*.
4. Look at the screen for a few seconds (calibration). Then leave the frame for 5 s, turn your head
   for 5 s, hold up a phone, and have a consenting friend join.
5. Stop, download the PDF and CSV, and mark events reviewed or dismissed.
6. `python scripts/seed_demo.py --remove` removes the samples.

A video filmed on your own phone works as the demo source (MP4 H.264 or WebM). No webcam is needed.

## Configuration
Defaults are in `config.py`; override with environment variables:
```powershell
$env:EPA_MIN_NO_FACE = "5"; $env:EPA_PHONE_CONFIDENCE = "0.35"; python app.py
```
| Setting | Default | Meaning |
|---|---|---|
| FACE_CONFIDENCE / PHONE_CONFIDENCE | 0.6 / 0.45 | model thresholds |
| MIN_NO_FACE, MIN_MULTIPLE_FACES, MIN_HEAD_AWAY, MIN_PHONE | 3, 1.5, 3, 1 s | minimum duration |
| COOLDOWN / RELEASE_GRACE / MAX_FRAME_GAP | 5 / 1 / 3 s | duplicate control, flicker, missing frames |
| HEAD_YAW_THRESHOLD / HEAD_PITCH_THRESHOLD | 0.22 / 0.15 | offset from calibrated neutral |
| LOW_LIGHT_LEVEL | 40 | mean grey level treated as uncertain |

## API
All responses are JSON unless noted. `POST`, `PATCH` and `DELETE` require the header `X-Proctor-Request: 1`.
Errors look like `{"error": "message"}`.

| Method and path | Body / query | Result |
|---|---|---|
| GET `/api/health` | | status, phone model availability |
| GET `/api/sessions` | | sessions with event counts |
| POST `/api/sessions` | `{"mode":"webcam"\|"video","consent":true,"label":""}` | 201, new session |
| POST `/api/sessions/<id>/start` | | active session |
| POST `/api/sessions/<id>/frames` | multipart: `frame` (JPEG), `t` (seconds) | boxes, head state, active events |
| POST `/api/sessions/<id>/camera` | `{"status":"lost"\|"restored","t":12.5}` | ok |
| POST `/api/sessions/<id>/stop` | `{"t":60}` | stopped session |
| GET `/api/sessions/<id>` | | session and its events |
| DELETE `/api/sessions/<id>` | | deletes session, events, reviews |
| GET `/api/events` | filters, `review_status` | events |
| PATCH `/api/events/<id>/review` | `{"status":"reviewed","note":""}` | updated status |
| GET `/api/analytics` | filters | totals, by type, review, history, sessions, timeline |
| GET `/api/export/events.csv` | filters | CSV |
| GET `/api/sessions/<id>/export.csv` | | CSV |
| GET `/api/sessions/<id>/report.pdf` | | PDF |

Filters: `session_id`, `event_type`, `date_from`, `date_to`, `tz_offset` (minutes east of UTC), `include_synthetic=0`.

PowerShell example:
```powershell
$h = @{ "X-Proctor-Request" = "1" }
Invoke-RestMethod http://127.0.0.1:5000/api/sessions -Method Post -Headers $h `
  -ContentType "application/json" -Body '{"mode":"webcam","consent":true}'
```

## Testing
```powershell
python -m pytest -v
```
API tests use a fake detector, so they need no camera. They do not measure model accuracy.
For accuracy and speed see [docs/evaluation.md](docs/evaluation.md). No accuracy figures are claimed here.

## Screenshots
Add your own real captures (`Win + Shift + S`) to `docs/screenshots/`:
`monitor.png` (live boxes), `dashboard.png` (charts, with synthetic data visibly labelled),
`report.png` (PDF page). Show only people who agreed to appear, then embed them here with
`![Monitor](docs/screenshots/monitor.png)`.

## Privacy, limitations and responsible use
- Frames are processed in memory and never written to disk. The app binds to 127.0.0.1 only.
- There is no login or database encryption: anyone using your Windows account can read the data.
- Delete sessions from the dashboard. Remove all data by deleting the `data` folder while the app is stopped.
- Events are **not proof of cheating**. Looking away can mean thinking, note-taking where allowed,
  a disability, or a camera placed to one side. Absence of events proves nothing.
- Head orientation is a landmark-ratio approximation calibrated from the first frames. If you look away
  during calibration, start a new session.
- The small phone model can miss phones (especially small, dark or partly hidden) or mistake objects.
- Detection quality may differ across skin tones, head coverings, glasses and lighting. Evaluate before use.
- A browser cannot be trusted as an anti-tamper system: a video file or virtual camera can be substituted.
- Minimise the window or switch tabs and the browser may slow capture; gaps over 3 s are not counted.
- A real deployment would need legal review, informed consent, an appeal process, authentication and HTTPS.

## Future improvements
Proctor login and roles; WebSocket frame streaming; adjustable calibration button; a larger or
fine-tuned phone model evaluated on consented data; encrypted storage and retention periods;
Docker packaging.

## GitHub description and topics
**Description:** Local, privacy-conscious exam monitoring and analytics with Flask, MediaPipe, YOLOX and SQLite, built for human review.
**Topics:** `computer-vision` `flask` `mediapipe` `yolox` `opencv` `sqlite` `pandas` `data-analytics` `python` `proctoring`

## License
MIT (see `LICENSE`; add your name). Third-party components keep their own licenses.
