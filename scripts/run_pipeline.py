#!/usr/bin/env python
"""Run the StoreIQ streaming pipeline standalone.

Examples
--------
# stream the synthetic store-day into an in-memory store, fast:
python scripts/run_pipeline.py --source synthetic --speed 300

# replay the provided sample at real-ish time into a DuckDB file:
python scripts/run_pipeline.py --source replay --speed 60 --db data/storeiq.duckdb

# production-shaped: consume via Redis Streams (start redis first)
STOREIQ_BUS=redis python scripts/run_pipeline.py --source synthetic --burst
"""
from __future__ import annotations

import argparse
import json

from storeiq.analytics.engine import AnalyticsEngine
from storeiq.analytics.store import AnalyticsStore
from storeiq.anomaly.detectors import AnomalyDetector
from storeiq.ingest.pos_loader import load_pos
from storeiq.config import settings
from storeiq.pipeline import Pipeline


def main() -> None:
    ap = argparse.ArgumentParser(description="Run the StoreIQ pipeline")
    ap.add_argument("--source", choices=["synthetic", "replay"], default="synthetic")
    ap.add_argument("--speed", type=float, default=300.0, help="time compression (higher=faster)")
    ap.add_argument("--burst", action="store_true", help="ignore timing, emit ASAP")
    ap.add_argument("--db", default=":memory:", help="DuckDB path (default in-memory)")
    ap.add_argument("--visitors", type=int, default=220)
    ap.add_argument("--summary", action="store_true", help="print analytics+anomalies at end")
    args = ap.parse_args()

    store = AnalyticsStore(args.db)
    pipe = Pipeline(store)
    pipe.backfill_sample()
    store.load_pos(load_pos(settings.pos_path))

    print(f"▶ streaming source={args.source} speed={args.speed} burst={args.burst} "
          f"bus={type(pipe.bus).__name__}")
    result = pipe.run_blocking(source=args.source, speed=args.speed,
                               burst=args.burst, n_visitors=args.visitors)
    print(f"✓ done: {result} stored={store.count_events()}")

    if args.summary:
        eng = AnalyticsEngine(store)
        det = AnomalyDetector(store)
        print("\n=== OVERVIEW ===")
        print(json.dumps(eng.overview(), indent=2, default=str))
        alerts = det.scan()
        print(f"\n=== ANOMALIES ({len(alerts)}) ===")
        for a in alerts[:15]:
            print(f"  [{a.severity.value:<8}] {a.type:<18} {a.message}")


if __name__ == "__main__":
    main()
