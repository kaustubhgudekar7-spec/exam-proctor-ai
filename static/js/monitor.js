"use strict";
/* The browser is the only owner of the camera. It sends downscaled JPEG frames to
   the local Flask server, so the backend never opens the webcam. */

const FRAME_INTERVAL_MS = 250;   // at most 4 frames per second
const FRAME_WIDTH = 640;
const video = $("video");
const overlay = $("overlay");
const capture = document.createElement("canvas");

let session = null;
let stream = null;
let fileUrl = null;
let running = false;
let startedAt = 0;
let cameraLost = false;
let loopTimer = null;
let clockTimer = null;

const mode = () => document.querySelector("input[name=mode]:checked").value;
const elapsed = () => (session.mode === "video" ? video.currentTime : (performance.now() - startedAt) / 1000);

function updateStartButton() {
  const fileMissing = mode() === "video" && !$("file").files.length;
  $("start").disabled = running || !$("consent").checked || fileMissing;
}

document.querySelectorAll("input[name=mode]").forEach((radio) => radio.addEventListener("change", () => {
  $("fileRow").hidden = mode() !== "video";
  updateStartButton();
}));
$("consent").addEventListener("change", updateStartButton);
$("file").addEventListener("change", updateStartButton);
$("start").addEventListener("click", start);
$("stop").addEventListener("click", () => stop("Stopped"));

const CAMERA_ERRORS = {
  NotAllowedError: "Camera access was denied. Allow it from the camera icon in the address bar, and check Windows Settings > Privacy & security > Camera.",
  NotFoundError: "No camera was found. Connect one, or use the local video demo mode.",
  NotReadableError: "The camera is in use by another application (for example Teams or Zoom). Close it and try again.",
};

async function openSource(sourceMode) {
  if (sourceMode === "webcam") {
    if (!navigator.mediaDevices?.getUserMedia) {
      throw new Error("This browser cannot open the camera. Use Chrome or Edge at http://127.0.0.1:5000.");
    }
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: { width: 640, height: 480 }, audio: false });
    } catch (error) {
      throw new Error(CAMERA_ERRORS[error.name] || `Camera unavailable: ${error.message}`);
    }
    video.srcObject = stream;
    watchTrack(stream.getVideoTracks()[0]);
  } else {
    fileUrl = URL.createObjectURL($("file").files[0]);
    video.src = fileUrl;
  }
  try {
    await video.play();
  } catch {
    throw new Error("This video cannot be played. Use an MP4 (H.264) or WebM file.");
  }
}

function watchTrack(track) {
  track.addEventListener("ended", () => reportCamera(true));
  track.addEventListener("mute", () => reportCamera(true));
  track.addEventListener("unmute", () => reportCamera(false));
}

async function reportCamera(lost) {
  if (!running || lost === cameraLost) return;
  cameraLost = lost;
  $("status").textContent = lost ? "Camera unavailable" : "Monitoring";
  showError(lost ? "The camera was disconnected or stopped sending video. Reconnect it, or stop and start a new session." : "");
  try {
    await api(`/api/sessions/${session.id}/camera`, { method: "POST", json: { t: elapsed(), status: lost ? "lost" : "restored" } });
    await refreshFeed();
  } catch (error) {
    showError(error.message);
  }
}

function releaseSource() {
  if (stream) stream.getTracks().forEach((track) => track.stop());
  stream = null;
  video.pause();
  video.srcObject = null;
  video.removeAttribute("src");
  video.load();
  if (fileUrl) URL.revokeObjectURL(fileUrl);
  fileUrl = null;
}

async function start() {
  showError("");
  $("start").disabled = true;
  $("status").textContent = "Starting";
  const chosen = mode();
  try {
    await openSource(chosen);           // ask for the camera before creating a record
    const created = await api("/api/sessions", { method: "POST",
      json: { label: $("label").value, mode: chosen, consent: $("consent").checked } });
    session = await api(`/api/sessions/${created.id}/start`, { method: "POST" });
    const health = await api("/api/health");
    showError(health.phone_detection ? "" : "Phone detection is off because the model file is missing. Run: python scripts/download_models.py");
  } catch (error) {
    releaseSource();
    $("status").textContent = "Idle";
    showError(error.message);
    updateStartButton();
    return;
  }
  running = true;
  cameraLost = false;
  $("setup").hidden = true;
  document.body.classList.add("live");
  startedAt = performance.now();
  if (chosen === "video") video.currentTime = 0;
  $("stop").disabled = false;
  $("after").hidden = true;
  $("status").textContent = "Monitoring";
  $("count").textContent = "0";
  $("feed").replaceChildren(el("li", "No events yet.", "muted"));
  clockTimer = setInterval(() => { if (running) $("timer").textContent = clock(elapsed()); }, 500);
  if (chosen === "video") video.onended = () => stop("Video finished");
  loop();
}

async function loop() {
  if (!running) return;
  const began = performance.now();
  const track = stream?.getVideoTracks()[0];
  if (track && track.readyState === "ended") await reportCamera(true);
  if (!cameraLost && video.videoWidth) {
    try {
      await sendFrame();
    } catch (error) {
      if (error.status === 409 || error.status === 404) return stop("Session ended", false);
      showError(`${error.message}. Is the Python server still running?`);
    }
  }
  if (running) loopTimer = setTimeout(loop, Math.max(0, FRAME_INTERVAL_MS - (performance.now() - began)));
}

async function sendFrame() {
  const scale = Math.min(1, FRAME_WIDTH / video.videoWidth);
  capture.width = Math.round(video.videoWidth * scale);
  capture.height = Math.round(video.videoHeight * scale);
  const t = elapsed();
  capture.getContext("2d").drawImage(video, 0, 0, capture.width, capture.height);
  const blob = await new Promise((resolve) => capture.toBlob(resolve, "image/jpeg", 0.8));
  const form = new FormData();
  form.append("t", t.toFixed(3));
  form.append("frame", blob, "frame.jpg");
  const sentFor = session.id;
  const result = await api(`/api/sessions/${sentFor}/frames`, { method: "POST", body: form });
  if (!running || session.id !== sentFor) return;
  draw(result);
  if (result.new_events.length || result.active.length !== Number($("indicators").dataset.active || 0)) {
    await refreshFeed();
  }
  showIndicators(result);
}

function draw(result) {
  overlay.width = video.videoWidth;
  overlay.height = video.videoHeight;
  const ctx = overlay.getContext("2d");
  ctx.lineWidth = Math.max(2, overlay.width / 250);
  ctx.font = `${Math.max(14, overlay.width / 40)}px sans-serif`;
  const box = (item, color, name) => {
    const [x, y, w, h] = item.box;
    ctx.strokeStyle = ctx.fillStyle = color;
    ctx.strokeRect(x * overlay.width, y * overlay.height, w * overlay.width, h * overlay.height);
    ctx.fillText(`${name} ${Math.round(item.confidence * 100)}%`, x * overlay.width + 4, Math.max(16, y * overlay.height - 6));
  };
  result.faces.forEach((face) => box(face, "#30d158", "face"));
  result.phones.forEach((phone) => box(phone, "#ffb020", "phone"));
}

const LABELS = { no_face: "No face visible", multiple_faces: "Multiple faces", head_away: "Head turned away",
  phone_visible: "Phone visible", camera_unavailable: "Camera unavailable" };

function showIndicators(result) {
  const chips = result.active.map((name) => el("span", LABELS[name], "chip alert"));
  if (result.low_light) chips.push(el("span", "Low light: results uncertain", "chip"));
  if (!chips.length) chips.push(el("span", "No active events", "chip good"));
  $("indicators").replaceChildren(...chips);
  $("indicators").dataset.active = result.active.length;
  const head = result.head;
  $("banner").hidden = !result.active.length;
  $("banner").textContent = result.active.map((name) => LABELS[name]).join(" · ");
  $("calibration").hidden = head.status !== "calibrating";
  $("calibrationBar").value = head.progress || 0;
  $("head").textContent = head.status === "calibrating" ? `Calibrating ${Math.round(head.progress * 100)}%`
    : { forward: "Forward", away: "Turned away", unknown: "Uncertain" }[head.status];
  $("perf").textContent = `Inference ${result.inference_ms} ms per frame`;
}

async function refreshFeed() {
  const data = await api(`/api/sessions/${session.id}`);
  $("count").textContent = data.events.length;
  if (!data.events.length) return;
  $("feed").replaceChildren(...data.events.slice().reverse().map((event) => {
    const extra = [event.duration_seconds === null ? "ongoing" : `${event.duration_seconds.toFixed(1)} s`];
    if (event.confidence !== null) extra.push(`confidence ${event.confidence.toFixed(2)}`);
    const item = el("li", `${clock(event.offset_seconds)}  ${event.title}`, `ev ${event.event_type}`);
    item.append(el("div", extra.join(", "), "muted"));
    return item;
  }));
}

async function stop(label, tellServer = true) {
  if (!running) return;
  const t = elapsed();
  running = false;
  clearTimeout(loopTimer);
  clearInterval(clockTimer);
  video.onended = null;
  releaseSource();                      // the camera light goes off here
  overlay.getContext("2d").clearRect(0, 0, overlay.width, overlay.height);
  $("indicators").replaceChildren();
  $("indicators").dataset.active = 0;
  $("stop").disabled = true;
  $("setup").hidden = false;
  document.body.classList.remove("live");
  $("banner").hidden = true;
  $("calibration").hidden = true;
  $("status").textContent = label;
  try {
    if (tellServer) await api(`/api/sessions/${session.id}/stop`, { method: "POST", json: { t } });
    await refreshFeed();
    $("pdf").href = `/api/sessions/${session.id}/report.pdf`;
    $("csv").href = `/api/sessions/${session.id}/export.csv`;
    $("review").href = `/dashboard?session=${session.id}`;
    $("after").hidden = false;
  } catch (error) {
    showError(error.message);
  }
  updateStartButton();
}

window.addEventListener("pagehide", () => {
  if (!running) return;
  api(`/api/sessions/${session.id}/stop`, { method: "POST", json: { t: elapsed() }, keepalive: true }).catch(() => {});
  releaseSource();
});
