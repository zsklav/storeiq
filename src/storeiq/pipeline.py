"""The streaming pipeline: source -> bus -> consumer -> analytics store.

This is the runtime spine that connects the pieces:

    [replay JSONL | synthetic | CV]  --produce-->  EventBus
                                                      |
                                          consume + persist
                                                      v
                                               AnalyticsStore (DuckDB)
                                                      |
                                         AnalyticsEngine / AnomalyDetector

Producer and consumer run on separate threads so the system behaves like the
real thing (independent produce/consume rates, backpressure via the queue).
The API embeds a Pipeline and starts it in the background; a CLI can run it
standalone against Redis.
"""
from __future__ import annotations

import threading
from typing import Iterator, Optional

from .analytics.store import AnalyticsStore
from .config import settings
from .ingest.normalizer import normalize_event
from .ingest.pos_loader import load_pos
from .ingest.replayer import load_all, pace
from .ingest.synthetic import generate_store_day
from .schemas.events import CanonicalEvent
from .streaming.bus import EventBus, InMemoryBus, get_bus


def make_source(
    source: str,
    speed: float,
    burst: bool,
    store_num: int = 1099,
    n_visitors: int = 220,
    seed: int = 7,
) -> Iterator[CanonicalEvent]:
    """Return a paced CanonicalEvent stream for the chosen source."""
    if source == "replay":
        events = load_all(settings.events_path)
    elif source == "synthetic":
        raw = generate_store_day(store_num=store_num, n_visitors=n_visitors, seed=seed)
        events = [e for e in (normalize_event(r, "synthetic") for r in raw) if e]
        events.sort(key=lambda e: e.timestamp)
    else:
        raise ValueError(f"unknown source '{source}'")
    return pace(events, speed=speed, burst=burst)


class Pipeline:
    def __init__(self, store: AnalyticsStore, bus: Optional[EventBus] = None) -> None:
        self.store = store
        self.bus = bus or get_bus()
        self.published = 0
        self.consumed = 0
        self._threads: list[threading.Thread] = []
        self._stop = threading.Event()

    # -- one-shot backfill (instant data for the API/dashboard) ------------
    def backfill_sample(self) -> dict:
        """Load the provided sample events + POS synchronously."""
        n_ev = 0
        for e in load_all(settings.events_path):
            self.store.insert_event(e)
            n_ev += 1
        n_pos = self.store.load_pos(load_pos(settings.pos_path))
        return {"events": n_ev, "pos_rows": n_pos}

    # -- streaming producer + consumer -------------------------------------
    def _produce(self, source, speed, burst, **kw) -> None:
        for ev in make_source(source, speed, burst, **kw):
            if self._stop.is_set():
                break
            self.bus.publish(ev)
            self.published += 1
        if isinstance(self.bus, InMemoryBus):
            self.bus.signal_done()

    def _consume(self) -> None:
        for ev in self.bus.consume(block=True):
            self.store.insert_event(ev)
            self.consumed += 1
            if self._stop.is_set():
                break

    def start_stream(self, source="synthetic", speed=120.0, burst=False, **kw) -> None:
        """Start producer + consumer threads; returns immediately."""
        c = threading.Thread(target=self._consume, name="storeiq-consumer", daemon=True)
        p = threading.Thread(target=self._produce, args=(source, speed, burst),
                             kwargs=kw, name="storeiq-producer", daemon=True)
        c.start()
        p.start()
        self._threads = [c, p]

    def run_blocking(self, source="synthetic", speed=120.0, burst=False, **kw) -> dict:
        """Run to completion (CLI use)."""
        self.start_stream(source, speed, burst, **kw)
        for t in self._threads:
            t.join()
        return {"published": self.published, "consumed": self.consumed}

    def stop(self) -> None:
        self._stop.set()

    def stats(self) -> dict:
        return {
            "published": self.published,
            "consumed": self.consumed,
            "stored_events": self.store.count_events(),
            "bus_backend": type(self.bus).__name__,
        }
