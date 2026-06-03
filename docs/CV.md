# CV Frontend — raw CCTV → events

The CV stack is **optional**: StoreIQ's analytics/anomaly/API/dashboard run on
the event stream regardless of where events come from. This module produces
events from real video in the *same schema*, so plugging in footage changes
nothing downstream.

## Why it's optional / lazy-loaded

`ultralytics` + `torch` + `opencv` are heavy and version-sensitive (need Python
3.10–3.13; the dev box ran 3.14 with no GPU). So [`cv/`](../src/storeiq/cv/)
imports those libs *inside* `run()` — importing the package never fails when
they're absent, and the test suite + pipeline never depend on them.

## Install

```bash
pip install ultralytics opencv-python-headless
# torch comes in with ultralytics; CPU wheels are fine (nano model is CPU-OK)
```

## How it works

[`cv/detector.py`](../src/storeiq/cv/detector.py) — `VideoEventExtractor`:

1. **Detect** persons with YOLOv8 (`classes=[0]`).
2. **Track** with ByteTrack (`model.track(..., tracker="bytetrack.yaml")`) for
   stable `track_id`s across frames.
3. **Localize** each track's floor point (bbox bottom-center) against zone
   polygons ([`cv/zones.py`](../src/storeiq/cv/zones.py), point-in-polygon).
4. **State machine** turns positions into events:
   - first sighting → `entry`
   - zone transition → `zone_exited` / `zone_entered`
   - track absent > gap → `exit`
5. **Emit** raw-schema dicts to a sink: JSONL file, or POST to `/api/ingest`.

## Calibrate zones

Zones are polygons in **image pixel coordinates**, per camera — open one frame,
read off the corner pixels, drop them into a JSON like
[`config/zones.example.json`](../config/zones.example.json). Polygons shouldn't
overlap.

## Run

```bash
# offline: video → JSONL (then replay it through the normal pipeline)
python scripts/run_cv.py --video data/raw/store.mp4 \
    --zones config/zones.example.json --camera CAM2 \
    --out data/samples/cv_events.jsonl

# live: video → API ingestion gateway
python scripts/run_cv.py --video data/raw/store.mp4 \
    --zones config/zones.example.json --api http://localhost:8000
```

Tune `--stride` (process every Nth frame) to trade accuracy for CPU.

## Honest gaps

- **Gender/age**: a person detector gives position + track, not soft biometrics.
  The CV path emits `gender=null`, `age=null`; the normalizer maps these to
  `Gender.U` / `None` so nothing breaks. A FairFace-style classifier would slot
  in at step 3 to populate them.
- **Entry/exit** uses first-seen / disappeared heuristics. A calibrated virtual
  doorway line gives cleaner counts and is the natural next step.
- **Queue events** (`queue_completed` / `queue_abandoned`) need queue-line
  geometry + join/serve logic on top of the BILLING zone — scoped, not yet built.
