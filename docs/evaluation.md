# Evaluation workflow

No results are published with this repository. Produce your own with the steps below.

## 1. Build a small test set
Record your own clips (or use clips from friends who consented in writing, or openly licensed video).
A practical target is 8 clips of about 2 minutes, one per condition:

| Condition tag | Setup |
|---|---|
| normal | good front light, camera at eye level; include every event type |
| low_light | one dim lamp |
| backlight | window behind you |
| camera_low | laptop on the desk looking up |
| camera_side | camera off to one side |
| occlusion | glasses, hand on face, partly hidden phone |
| hard_negatives | no real events: drinking, writing, thinking, holding a calculator or wallet |
| second_person | a consenting person passes behind you |

Keep videos in `evaluation/private/` (git-ignored). Record consent or license for each. Use separate
clips for tuning thresholds and for the final numbers, or the results will be optimistic.

## 2. Label by hand
Watch each clip in VLC and write one CSV per video (see `evaluation/labels_example.csv`):
`event_type,start_s,end_s`. Label what is really happening, not what you expect the software to see.

| event_type | Mark the interval when |
|---|---|
| no_face | no face is in the picture |
| multiple_faces | two or more real faces are in the picture |
| head_away | the head is clearly turned from the screen |
| phone_visible | a phone is visible to a person watching |

Start each clip with a few seconds facing the screen (calibration).

## 3. Manifest and run
`evaluation/manifest.csv`, paths relative to that folder:
```
video,labels,condition
private/normal.mp4,private/normal.csv,normal
```
```powershell
python scripts/evaluate.py --manifest evaluation/manifest.csv --out evaluation/results
```

## 4. Read the output
- **Detector level:** each sampled frame, raw detector/geometry flag against the label. This is model
  performance (plus the head threshold).
- **Event level:** events after duration and cooldown rules against labelled intervals at least as long
  as the minimum duration. Matching is one-to-one with 1 s tolerance.
- **The difference** between them shows what the rules add or lose. A second real event during the
  cooldown counts as a miss.
- **Latency / FPS:** detector time only, excluding browser capture and upload. Report your CPU with it.
- **False events per minute by condition:** compare conditions. Use `hard_negatives` in particular.

Camera-disconnect events are tested by unplugging the camera, not by this script.

## 5. Results template
| Item | Value |
|---|---|
| Date / commit | |
| CPU / RAM | |
| Videos / total minutes / people | |
| Thresholds changed from default | |
| Mean / p95 latency (ms), FPS | |

| Event type | Labelled events | Frame P / R / F1 | Event P / R / F1 | Main failure seen |
|---|---|---|---|---|
| no_face | | | | |
| multiple_faces | | | | |
| head_away | | | | |
| phone_visible | | | | |

With a handful of clips from one or two people, these figures describe your test set only.
