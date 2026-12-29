# Architecture and design decisions

## Frame pipeline
1. The browser opens the webcam or a local video and draws frames to a canvas (max 640 px wide).
2. It posts one JPEG and a timestamp, waits for the reply, then schedules the next (max 4 per second).
   Only one request is in flight, so a slow CPU lowers the frame rate instead of building a queue.
3. `detector.py` returns faces, phones, head ratios and brightness.
4. `session_service.py` turns them into True / False / None observations.
5. `event_engine.py` applies time rules and emits open/close changes, which are saved to SQLite.

## Decisions
| Decision | Why | Trade-off |
|---|---|---|
| Browser owns the camera | No Windows webcam contention; live preview is smooth | HTTP upload per frame |
| HTTP, not WebSockets | Simple to test and explain | Extra overhead; fine at 4 FPS |
| MediaPipe 0.10.21 solutions API | Face models are bundled, so no download | Older, legacy API; upgrading means moving to Tasks |
| YOLOX-Nano through OpenCV DNN | Apache-2.0, small, no extra runtime | Lower accuracy than larger models |
| Landmark ratios for head pose | No camera calibration; explainable | Approximate; needs neutral calibration |
| One server process, in-memory live state | Enough for a local app | Restart ends active sessions |

## Event rules
- A condition must hold continuously for its minimum duration before an event opens.
- The event starts at the first positive frame and ends at the last positive frame.
- Negative or uncertain frames shorter than the grace period do not split an event.
- After an event ends, the same type is suppressed for the cooldown.
- A gap longer than `MAX_FRAME_GAP` closes open events; unseen time is never counted.
- Camera loss is reported by the browser and recorded immediately.
- Low light: an empty detection means "unknown", not "absent". This also means a covered camera
  shows a low-light warning and does **not** raise a no-face event. A reviewer should note this.
- A phone can be detected with no face visible; each rule is independent.

## Database
```mermaid
erDiagram
  sessions ||--o{ events : has
  event_types ||--o{ events : classifies
  events ||--|| reviews : reviewed_by
  sessions { text id PK
    text label
    text mode
    text status
    text started_at
    real duration_seconds }
  events { int id PK
    text session_id FK
    text event_type FK
    text occurred_at
    real offset_seconds
    real duration_seconds
    real confidence }
  reviews { int event_id PK
    text status
    text note }
```
`duration_seconds` and `frames_processed` on sessions are running totals kept for convenience.

## Time
The database stores UTC ISO-8601 text. The browser displays local time, and date filters send the
UTC offset (+330 for India). The PDF shows UTC. Durations come from the browser's monotonic clock
(webcam) or video position (demo), so changing the system clock does not distort them.
For demo videos, event wall-clock time is session start plus video position.

## Confidence
Face events store the face detector score, phone events the phone score (maximum over the event).
"No face" and "camera unavailable" have no score. Scores are not calibrated probabilities of misconduct.

## Security
Loopback binding, Host header check, a custom header required for writes, parameterised SQL,
input validation, request size limit, CSV formula escaping, PDF text escaping, DOM text nodes only.
There is no authentication.
