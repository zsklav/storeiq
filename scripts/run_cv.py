#!/usr/bin/env python
"""Run the CV frontend on a CCTV video -> emit events (JSONL and/or live API).

Requires the optional CV stack:  pip install ultralytics opencv-python-headless

Examples
--------
# write events to a JSONL file you can later replay:
python scripts/run_cv.py --video data/raw/store.mp4 --zones config/zones.example.json \
    --camera CAM2 --out data/samples/cv_events.jsonl

# stream events live into a running StoreIQ API:
python scripts/run_cv.py --video data/raw/store.mp4 --zones config/zones.example.json \
    --api http://localhost:8000
"""
from __future__ import annotations

import argparse

import orjson

from storeiq.cv.detector import VideoEventExtractor
from storeiq.cv.zones import ZoneMap


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--zones", help="zones JSON (image-coord polygons)")
    ap.add_argument("--camera", default="CAM1")
    ap.add_argument("--store", type=int, default=1099)
    ap.add_argument("--model", default="yolov8n.pt")
    ap.add_argument("--stride", type=int, default=3)
    ap.add_argument("--out", help="write events to this JSONL file")
    ap.add_argument("--api", help="POST events to this StoreIQ API base URL")
    args = ap.parse_args()

    zones = ZoneMap.from_json(args.zones) if args.zones else None
    extractor = VideoEventExtractor(
        store_num=args.store, camera_id=args.camera,
        model_name=args.model, frame_stride=args.stride, zones=zones,
    )

    sinks = []
    if args.out:
        fh = open(args.out, "wb")
        sinks.append(lambda e: fh.write(orjson.dumps(e) + b"\n"))
    if args.api:
        import requests
        sess = requests.Session()
        sinks.append(lambda e: sess.post(f"{args.api}/api/ingest", json=e, timeout=2))
    if not sinks:
        sinks.append(lambda e: print(orjson.dumps(e).decode()))

    def emit(e: dict) -> None:
        for s in sinks:
            s(e)

    print(f"▶ processing {args.video} (model={args.model}, stride={args.stride})")
    counts = extractor.run(args.video, emit)
    print(f"✓ emitted: {counts}")


if __name__ == "__main__":
    main()
