"""Replay a JSONL event file as a *live* stream.

The challenge ships a static `sample_events.jsonl`, but a Store Intelligence
system is a streaming system. The replayer reconstructs the original wall-clock
cadence (scaled by `replay_speed`) so the rest of the pipeline behaves exactly
as it would against a live CV feed — same backpressure, same ordering, same
real-time analytics. Swap this generator for a Kafka/Redis consumer in prod and
nothing downstream changes.
"""
from __future__ import annotations

import time
from pathlib import Path
from typing import Iterator

import orjson

from ..config import settings
from ..schemas.events import CanonicalEvent
from .normalizer import normalize_event


def _read_normalized(path: str | Path) -> list[CanonicalEvent]:
    path = Path(path)
    events: list[CanonicalEvent] = []
    with path.open("rb") as fh:
        for line in fh:
            line = line.strip()
            if not line:
                continue
            try:
                raw = orjson.loads(line)
            except orjson.JSONDecodeError:
                continue
            ev = normalize_event(raw, source="replay")
            if ev is not None:
                events.append(ev)
    # Out-of-order arrival is normal in multi-camera feeds; sort by event time
    # so analytics see a coherent timeline.
    events.sort(key=lambda e: e.timestamp)
    return events


def pace(
    events: list[CanonicalEvent],
    speed: float | None = None,
    burst: bool | None = None,
) -> Iterator[CanonicalEvent]:
    """Yield pre-sorted events pacing them to their original timeline.

    speed : wall-clock compression factor (60 => 1 real sec per simulated min).
    burst : if True, ignore gaps and emit as fast as possible (load testing).

    Shared by file replay and the synthetic generator so both feed the pipeline
    with identical streaming semantics.
    """
    speed = speed if speed is not None else settings.replay_speed
    burst = burst if burst is not None else settings.replay_burst
    if not events:
        return
    prev_ts = events[0].timestamp
    for ev in events:
        if not burst and speed > 0:
            gap = (ev.timestamp - prev_ts).total_seconds() / speed
            if gap > 0:
                time.sleep(min(gap, 5.0))  # cap so a big jump doesn't stall demo
        prev_ts = ev.timestamp
        yield ev


def replay_events(
    path: str | Path | None = None,
    speed: float | None = None,
    burst: bool | None = None,
) -> Iterator[CanonicalEvent]:
    """Yield CanonicalEvents from a JSONL file, paced to the original timeline."""
    events = _read_normalized(path or settings.events_path)
    yield from pace(events, speed, burst)


def load_all(path: str | Path | None = None) -> list[CanonicalEvent]:
    """Non-streaming load (for batch backfill / tests)."""
    return _read_normalized(path or settings.events_path)
