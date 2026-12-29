"use strict";
const charts = {};
const COLORS = { no_face: "#4f8cff", multiple_faces: "#a970ff", head_away: "#2fbf9f",
  phone_visible: "#f5a524", camera_unavailable: "#e5484d" };
let requested = new URLSearchParams(location.search).get("session") || "";
let loadNumber = 0;

function query() {
  const params = new URLSearchParams({ tz_offset: String(-new Date().getTimezoneOffset()),
    include_synthetic: $("fSynthetic").checked ? "1" : "0" });
  for (const [id, key] of [["fSession", "session_id"], ["fType", "event_type"], ["fFrom", "date_from"], ["fTo", "date_to"]]) {
    if ($(id).value) params.set(key, $(id).value);
  }
  return params.toString();
}

function draw(id, config, empty) {
  charts[id]?.destroy();
  $(id).parentElement.classList.toggle("is-empty", empty);
  const style = getComputedStyle(document.documentElement);
  Chart.defaults.color = style.getPropertyValue("--muted").trim();
  Chart.defaults.borderColor = style.getPropertyValue("--line").trim();
  config.options = { maintainAspectRatio: false, animation: false, ...config.options };
  charts[id] = new Chart($(id), config);
}

async function loadSessionList() {
  const sessions = await api("/api/sessions");
  const select = $("fSession");
  const current = requested || select.value;
  requested = "";
  select.replaceChildren(new Option("All sessions", ""), ...sessions.map((s) =>
    new Option(`${s.id} ${s.label}${s.mode === "synthetic" ? " (synthetic)" : ""}`, s.id)));
  select.value = sessions.some((s) => s.id === current) ? current : "";
}

async function load() {
  const mine = ++loadNumber;
  try {
    const q = query();
    const eventsQuery = new URLSearchParams(q);
    const [data, events] = await Promise.all([api(`/api/analytics?${q}`), api(`/api/events?${eventsQuery}`)]);
    if (mine !== loadNumber) return;   // a newer filter change is in progress
    showError("");
    render(data, events);
    $("exportAll").href = `/api/export/events.csv?${q}`;
  } catch (error) {
    showError(error.message);
  }
}

function render(data, events) {
  const t = data.totals;
  $("tSessions").textContent = t.sessions;
  $("tTime").textContent = clock(t.monitored_seconds);
  $("tEvents").textContent = t.events;
  $("tRate").textContent = t.events_per_minute ?? "n/a";

  draw("cType", { type: "bar", data: { labels: data.by_type.map((r) => r.title.replace(" (approx.)", "")),
    datasets: [{ label: "Events", data: data.by_type.map((r) => r.count), backgroundColor: data.by_type.map((r) => COLORS[r.code]) }] },
    options: { indexAxis: "y", plugins: { legend: { display: false } }, scales: { x: { ticks: { precision: 0 } } } } }, !t.events);

  draw("cReview", { type: "doughnut", data: { labels: ["Pending", "Reviewed", "Dismissed"],
    datasets: [{ data: [data.review.pending, data.review.reviewed, data.review.dismissed],
      backgroundColor: ["#f5a524", "#30a46c", "#8793a6"] }] } }, !t.events);

  draw("cTimeline", { type: "scatter", data: { datasets: data.by_type.filter((r) => r.count).map((r) => ({
    label: r.title.replace(" (approx.)", ""), backgroundColor: COLORS[r.code], pointRadius: 5,
    data: data.timeline.filter((e) => e.event_type === r.code).map((e) => ({ x: e.offset_seconds / 60, y: r.title.replace(" (approx.)", "") })) })) },
    options: { scales: { x: { type: "linear", beginAtZero: true, title: { display: true, text: "minutes" } },
      y: { type: "category", labels: data.by_type.filter((r) => r.count).map((r) => r.title.replace(" (approx.)", "")), offset: true } },
      plugins: { legend: { display: false } } } }, !t.events);

  draw("cHistory", { type: "bar", data: { labels: data.history.map((h) => h.date), datasets: [
    { label: "Events", data: data.history.map((h) => h.events), backgroundColor: "#4f8cff" },
    { label: "Sessions", data: data.history.map((h) => h.sessions), backgroundColor: "#8793a6" }] },
    options: { scales: { y: { beginAtZero: true, ticks: { precision: 0 } } } } }, !data.history.length);

  renderSessions(data.sessions);
  renderEvents(events);
}

function row(values) {
  const tr = document.createElement("tr");
  for (const value of values) {
    const td = document.createElement("td");
    if (value instanceof Node) td.append(value); else td.textContent = value;
    tr.append(td);
  }
  return tr;
}

function emptyRow(columns, text) {
  const tr = row([text]);
  tr.firstChild.colSpan = columns;
  return tr;
}

function link(text, href) {
  const a = el("a", text, "button ghost small");
  a.href = href;
  return a;
}

function renderSessions(sessions) {
  $("sessionRows").replaceChildren(...(sessions.length ? sessions.map((s) => {
    const actions = el("span");
    const remove = el("button", "Delete", "danger small");
    remove.type = "button";
    remove.addEventListener("click", async () => {
      if (!confirm(`Permanently delete session ${s.id} and all of its events?`)) return;
      try {
        await api(`/api/sessions/${s.id}`, { method: "DELETE" });
        await loadSessionList();
        await load();
      } catch (error) { showError(error.message); }
    });
    actions.append(link("PDF", `/api/sessions/${s.id}/report.pdf`), " ", link("CSV", `/api/sessions/${s.id}/export.csv`), " ", remove);
    return row([s.id, s.label || "-", el("span", s.mode === "synthetic" ? "SYNTHETIC" : s.mode, `tag ${s.mode}`),
      s.started_at ? new Date(s.started_at).toLocaleString() : "-", clock(s.duration_seconds),
      s.events, s.events_per_minute ?? "n/a", actions]);
  }) : [emptyRow(8, "No sessions yet. Start one on the Monitor page or run scripts/seed_demo.py.")]));
}

function renderEvents(events) {
  $("eventRows").replaceChildren(...(events.length ? events.slice().reverse().map((e) => {
    const select = document.createElement("select");
    ["pending", "reviewed", "dismissed"].forEach((s) => select.add(new Option(s, s)));
    select.value = e.review_status;
    const note = document.createElement("input");
    note.value = e.review_note;
    note.maxLength = 500;
    note.placeholder = "optional";
    const save = async () => {
      try {
        await api(`/api/events/${e.id}/review`, { method: "PATCH", json: { status: select.value, note: note.value } });
        await load();
      } catch (error) { showError(error.message); }
    };
    select.addEventListener("change", save);
    note.addEventListener("change", save);
    return row([new Date(e.occurred_at).toLocaleString(), e.session_id, el("span", e.title, `tag ${e.event_type}`),
      e.duration_seconds === null ? "ongoing" : `${e.duration_seconds.toFixed(1)} s`,
      e.confidence === null ? "-" : e.confidence.toFixed(2), select, note]);
  }) : [emptyRow(7, "No events for these filters.")]));
}

["fSession", "fType", "fFrom", "fTo", "fSynthetic"].forEach((id) => $(id).addEventListener("change", load));
document.addEventListener("themechange", load);
loadSessionList().then(load).catch((error) => showError(error.message));
