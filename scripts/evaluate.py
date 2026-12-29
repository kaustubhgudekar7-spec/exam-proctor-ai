"""Evaluate detection and event rules on your own labelled videos.

    python scripts/evaluate.py --manifest evaluation/manifest.csv --out evaluation/results

manifest.csv : video,labels,condition        (paths are relative to the manifest)
labels CSV   : event_type,start_s,end_s      (intervals where the condition is really true)

Two levels are reported:
  * detector level - each sampled frame's raw model/geometry output vs the labels
  * event level    - events produced by the rules vs labelled intervals long enough to trigger
"""
import argparse
import csv
import json
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import cv2                                            # noqa: E402

from config import Config                             # noqa: E402
from proctor.detector import Detector                 # noqa: E402
from proctor.event_engine import EventEngine          # noqa: E402
from proctor.session_service import SessionService, LiveState   # noqa: E402

SCORED = ["no_face", "multiple_faces", "head_away", "phone_visible"]


def scores(tp, fp, fn):
    precision = tp / (tp + fp) if tp + fp else None
    recall = tp / (tp + fn) if tp + fn else None
    f1 = None
    if precision is not None and recall is not None:
        f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def match_events(predicted, truth, tolerance=1.0):
    """One-to-one matching of (start, end) intervals that overlap within `tolerance` s."""
    unused = list(truth)
    tp = 0
    for start, end in sorted(predicted):
        hit = next((g for g in unused if start <= g[1] + tolerance and end >= g[0] - tolerance), None)
        if hit:
            unused.remove(hit)
            tp += 1
    return tp, len(predicted) - tp, len(unused)


def read_labels(path):
    labels = {name: [] for name in SCORED}
    with open(path, newline="", encoding="utf-8-sig") as handle:
        for row in csv.DictReader(handle):
            name, start, end = row["event_type"].strip(), float(row["start_s"]), float(row["end_s"])
            if name not in labels or end <= start:
                raise ValueError(f"Bad label row in {path}: {row}")
            labels[name].append((start, end))
    return labels


def run_video(video_path, detector, config, fps):
    """Feed sampled frames through the same observation and event code as the app."""
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise FileNotFoundError(f"Cannot open video: {video_path}")
    source_fps = capture.get(cv2.CAP_PROP_FPS) or 30.0
    service = SessionService(config, detector)   # used for observe(); writes nothing
    live = LiveState(config)
    frames, latencies, events = [], [], []
    index, next_t, t = 0, 0.0, 0.0
    while True:
        ok, image = capture.read()
        if not ok:
            break
        t = index / source_fps
        index += 1
        if t + 1e-9 < next_t:
            continue
        next_t += 1.0 / fps
        if image.shape[1] > 640:
            image = cv2.resize(image, (640, int(image.shape[0] * 640 / image.shape[1])))
        began = time.perf_counter()
        result = detector.process(image)
        latencies.append((time.perf_counter() - began) * 1000)
        observations, _ = service.observe(live, result)
        frames.append((t, {name: observations[name][0] for name in SCORED}))
        events += [e for kind, e in live.engine.update(t, observations) if kind == "open"]
    capture.release()
    live.engine.close_all(t)
    predicted = {name: [(e.start, e.start + (e.duration or 0)) for e in events if e.type == name]
                 for name in SCORED}
    return frames, predicted, latencies, t


def evaluate(manifest, fps):
    config = {k: getattr(Config, k) for k in dir(Config) if k.isupper()}
    detector = Detector(config)
    frame_counts = {n: [0, 0, 0] for n in SCORED}
    event_counts = {n: [0, 0, 0] for n in SCORED}
    conditions, latencies = {}, []
    with open(manifest, newline="", encoding="utf-8-sig") as handle:
        rows = list(csv.DictReader(handle))
    if not rows:
        raise ValueError("The manifest has no videos. Add rows first (see docs/evaluation.md).")
    for row in rows:
        labels = read_labels(manifest.parent / row["labels"])
        frames, predicted, video_latency, length = run_video(
            manifest.parent / row["video"], detector, config, fps)
        latencies += video_latency
        condition = conditions.setdefault(row["condition"], {"videos": 0, "minutes": 0.0, "false_events": 0})
        condition["videos"] += 1
        condition["minutes"] += length / 60
        for name in SCORED:
            if name == "phone_visible" and not detector.phone_available:
                continue
            for t, states in frames:
                actual = any(s <= t <= e for s, e in labels[name])
                flagged = states[name] is True   # "uncertain" counts as not flagged
                frame_counts[name][0] += actual and flagged
                frame_counts[name][1] += flagged and not actual
                frame_counts[name][2] += actual and not flagged
            long_enough = [(s, e) for s, e in labels[name] if e - s >= config["MIN_DURATION"][name]]
            tp, fp, fn = match_events(predicted[name], long_enough)
            for i, value in enumerate((tp, fp, fn)):
                event_counts[name][i] += value
            condition["false_events"] += fp
    for condition in conditions.values():
        condition["false_events_per_minute"] = (
            condition["false_events"] / condition["minutes"] if condition["minutes"] else None)
    ordered = sorted(latencies)
    mean = statistics.mean(ordered) if ordered else 0
    return {
        "videos": len(rows), "frames": len(ordered), "sample_fps": fps,
        "phone_detection_evaluated": detector.phone_available,
        "latency_ms": {"mean": mean, "median": statistics.median(ordered) if ordered else 0,
                       "p95": ordered[int(0.95 * (len(ordered) - 1))] if ordered else 0},
        "approx_inference_fps": 1000 / mean if mean else 0,
        "detector_level": {n: scores(*c) for n, c in frame_counts.items()},
        "event_level": {n: scores(*c) for n, c in event_counts.items()},
        "conditions": conditions,
    }


def to_markdown(results):
    show = lambda v: "n/a" if v is None else f"{v:.2f}"
    lines = [f"# Evaluation results", "",
             f"Videos: {results['videos']} | Sampled frames: {results['frames']} at {results['sample_fps']} FPS",
             "", "Latency (ms): " + ", ".join(f"{k} {v:.1f}" for k, v in results["latency_ms"].items()),
             f"Approximate inference FPS: {results['approx_inference_fps']:.1f}"]
    for level in ("detector_level", "event_level"):
        lines += ["", f"## {level.replace('_', ' ').title()}", "",
                  "| Type | TP | FP | FN | Precision | Recall | F1 |", "|---|---|---|---|---|---|---|"]
        for name, s in results[level].items():
            lines.append(f"| {name} | {s['tp']} | {s['fp']} | {s['fn']} | "
                         f"{show(s['precision'])} | {show(s['recall'])} | {show(s['f1'])} |")
    lines += ["", "## False events by condition", "",
              "| Condition | Videos | Minutes | False events | Per minute |", "|---|---|---|---|---|"]
    for name, c in results["conditions"].items():
        lines.append(f"| {name} | {c['videos']} | {c['minutes']:.1f} | {c['false_events']} | "
                     f"{show(c['false_events_per_minute'])} |")
    return "\n".join(lines) + "\n"


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--manifest", default="evaluation/manifest.csv", type=Path)
    parser.add_argument("--out", default="evaluation/results", type=Path)
    parser.add_argument("--fps", default=4.0, type=float)
    args = parser.parse_args()
    if not 0 < args.fps <= 30:
        parser.error("--fps must be between 0 and 30")
    try:
        results = evaluate(args.manifest, args.fps)
    except (OSError, ValueError, KeyError) as exc:
        sys.exit(f"Evaluation failed: {exc}")
    args.out.mkdir(parents=True, exist_ok=True)
    (args.out / "results.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
    (args.out / "results.md").write_text(to_markdown(results), encoding="utf-8")
    print(to_markdown(results))
