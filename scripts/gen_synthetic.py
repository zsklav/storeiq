#!/usr/bin/env python
"""Write a synthetic store-day to JSONL (same schema as the provided sample).

Useful for: a bigger replay file, load testing, or seeding a demo without the
raw videos.

    python scripts/gen_synthetic.py --visitors 300 --out data/samples/synthetic_events.jsonl
"""
from __future__ import annotations

import argparse

import orjson

from storeiq.ingest.synthetic import generate_store_day


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--visitors", type=int, default=220)
    ap.add_argument("--store", type=int, default=1099)
    ap.add_argument("--day", default="2026-03-10")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", default="data/samples/synthetic_events.jsonl")
    args = ap.parse_args()

    raw = generate_store_day(store_num=args.store, n_visitors=args.visitors,
                             day=args.day, seed=args.seed)
    with open(args.out, "wb") as fh:
        for r in raw:
            fh.write(orjson.dumps(r) + b"\n")
    print(f"✓ wrote {len(raw)} events -> {args.out}")


if __name__ == "__main__":
    main()
